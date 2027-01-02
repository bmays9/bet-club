"""
The news on the home page. Every message is worded here, and nowhere else.

The games call one function for each thing that happens. None of them can stop
a game: if a message can't be saved, it is logged and the game carries on.

Jobs run again and again, and on several servers at once, so:
  - news that must appear only once has a key
  - the leader of a game is remembered in NewsState, and only a change is news
"""
import logging
from functools import wraps

from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from .models import News, NewsState

logger = logging.getLogger(__name__)
Game = News.Game


# ---------------------------------------------
# Saving
# ---------------------------------------------

def never_fails(function):
    """A message going wrong must not undo the payout or pick it is about."""
    @wraps(function)
    def safe(*args, **kwargs):
        try:
            with transaction.atomic():
                return function(*args, **kwargs)
        except Exception:
            logger.exception("News not saved: %s", function.__name__)
    return safe


def _post(group, game, text, text_self="", *, actor=None, receiver=None,
          link="", key=None, replace=False):
    """key: post this only once. replace: update the one with this key instead."""
    values = dict(
        group=group, game=game, text=text, text_self=text_self,
        actor=actor, receiver=receiver, link=link,
    )
    if key is None:
        News.objects.create(**values)
    elif replace:
        News.objects.update_or_create(
            key=key, defaults={**values, "created_at": timezone.now()})
    else:
        News.objects.get_or_create(key=key, defaults=values)


def _changed(key, value, first):
    """
    True if value is different from last time. first: whether the first value
    ever seen counts as a change. Only one server gets True for each change.
    """
    state, created = NewsState.objects.get_or_create(key=key, defaults={"value": value})
    if created:
        return first
    return state.value != value and bool(
        NewsState.objects.filter(pk=state.pk, value=state.value).update(value=value)
    )


# ---------------------------------------------
# Wording
# ---------------------------------------------

def _money(amount):
    return f"£{amount:.2f}".removesuffix(".00")


def _number(points):
    """12.00 -> 12, 12.50 -> 12.5"""
    return f"{points:.2f}".rstrip("0").rstrip(".")


def _names(people):
    """Ann; Ann and Bob; Ann, Bob and Cat"""
    names = [getattr(p, "username", p) for p in people]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _count(number, thing):
    return f"{number} {thing}{'' if number == 1 else 's'}"


def _when(moment):
    return date_format(timezone.localtime(moment), "D j M, H:i")


def _leads(group, game, what, people, score, *, state, first, link):
    """
    News if the leader has changed. people: users, or names for anyone who isn't
    a member. A lead that changes hands twice in a day is one message.
    """
    ids = ",".join(sorted(str(getattr(p, "id", p)) for p in people))[:255]
    if not _changed(f"lead:{state}", ids, first):
        return
    only = people[0] if len(people) == 1 else None
    _post(
        group, game,
        f"{_names(people)} now {'leads' if only else 'share the lead in'} {what} {score}.",
        f"You now lead {what} {score}." if hasattr(only, "id") else "",
        actor=only if hasattr(only, "id") else None,
        link=link, key=f"lead:{state}:{timezone.localdate()}", replace=True,
    )


# ---------------------------------------------
# Score Predict
# ---------------------------------------------

@never_fails
def scores_entered(game, user):
    _post(game.group, Game.SCORES, f"{user.username} has entered Score Predict.",
          "You have entered Score Predict.", actor=user,
          link=reverse("game_detail", args=[game.id]), key=f"scores-in:{game.id}:{user.id}")


@never_fails
def scores_leader(game, people, points, played, matches):
    _leads(game.group, Game.SCORES, "Score Predict", people,
           f"with {_count(points, 'point')}, {played} of {matches} matches played",
           state=f"scores:{game.id}", first=True, link=reverse("game_detail", args=[game.id]))


@never_fails
def scores_won(game, winners, points, pot):
    link = reverse("game_detail", args=[game.id])
    if len(winners) == 1:
        rest = f"Score Predict with {_count(points, 'point')} and"
        _post(game.group, Game.SCORES,
              f"{winners[0].username} wins {rest} takes the {_money(pot)} pot.",
              f"You win {rest} take the {_money(pot)} pot.",
              actor=winners[0], link=link, key=f"scores-won:{game.id}")
    else:
        _post(game.group, Game.SCORES,
              f"{_names(winners)} tie on {_count(points, 'point')} in Score Predict "
              f"and share the {_money(pot)} pot.",
              link=link, key=f"scores-won:{game.id}")


# ---------------------------------------------
# Last Man Standing
# ---------------------------------------------

def _lms_link(game):
    return reverse("lms_game_detail", args=[game.id])


@never_fails
def lms_created(game, user, first_round):
    name = f"a new {game.get_league_display()} Last Man Standing game"
    starts = f" Round 1 starts {_when(first_round.start_date)}." if first_round else ""
    _post(game.group, Game.LMS, f"{user.username} has started {name}.{starts}",
          f"You have started {name}.{starts}", actor=user, link=_lms_link(game),
          key=f"lms-new:{game.id}")


@never_fails
def lms_picked(game, round_obj, user):
    """Says that they picked, never which team."""
    league = game.get_league_display()
    if round_obj.round_number == 1:
        text = f"entered {league} Last Man Standing."
    else:
        text = f"picked for round {round_obj.round_number} of {league} Last Man Standing."
    _post(game.group, Game.LMS, f"{user.username} has {text}", f"You have {text}",
          actor=user, link=_lms_link(game), key=f"lms-pick:{round_obj.id}:{user.id}")


@never_fails
def lms_team_given(game, round_obj, user, team, postponed=None):
    """An automatic pick. Only that player sees it, as picks may still be hidden."""
    league = game.get_league_display()
    why = (f"The {postponed} match was postponed" if postponed
           else f"You didn't pick in round {round_obj.round_number}")
    _post(game.group, Game.LMS, f"{why}, so you have {team} in {league} Last Man Standing.",
          receiver=user, link=_lms_link(game))


@never_fails
def lms_out(game, round_obj, user, pick):
    league = game.get_league_display()
    if pick is None:
        why = "no pick was made"
    else:
        why = f"{pick.team_name} {'drew' if pick.result == 'DRAW' else 'lost'}"
    rest = f"out of {league} Last Man Standing in round {round_obj.round_number}: {why}."
    _post(game.group, Game.LMS, f"{user.username} is {rest}", f"You are {rest}",
          actor=user, link=_lms_link(game), key=f"lms-out:{game.id}:{user.id}")


@never_fails
def lms_round_over(game, round_obj, standing, entered, next_round):
    text = (f"Round {round_obj.round_number} of {game.get_league_display()} Last Man Standing "
            f"is over. {standing} of {entered} players still in.")
    if next_round:
        text += f" Round {next_round.round_number} starts {_when(next_round.start_date)}."
    _post(game.group, Game.LMS, text, link=_lms_link(game), key=f"lms-round:{round_obj.id}")


@never_fails
def lms_won(game, winner, pot):
    rest = f"the last one standing in the {game.get_league_display()} game and"
    _post(game.group, Game.LMS, f"{winner.username} is {rest} wins {_money(pot)}.",
          f"You are {rest} win {_money(pot)}.", actor=winner, link=_lms_link(game),
          key=f"lms-end:{game.id}")


@never_fails
def lms_nobody_won(game):
    _post(game.group, Game.LMS,
          f"Nobody is left standing in the {game.get_league_display()} game, "
          f"so it ends with no winner and nobody pays.",
          link=_lms_link(game), key=f"lms-end:{game.id}")


# ---------------------------------------------
# Golf
# ---------------------------------------------

def _golf_link(game):
    return reverse("golf_game_detail", args=[game.id])


def _event(game):
    """The Open stays as it is, Masters Tournament becomes the Masters Tournament."""
    name = game.event.name
    return name if name.lower().startswith("the ") else f"the {name}"


@never_fails
def golf_created(game, user):
    text = f"started a golf game for {_event(game)}."
    _post(game.group, Game.GOLF, f"{user.username} has {text}", f"You have {text}",
          actor=user, link=_golf_link(game), key=f"golf-new:{game.id}")


@never_fails
def golf_joined(game, user):
    text = f"joined the golf game for {_event(game)}."
    _post(game.group, Game.GOLF, f"{user.username} has {text}", f"You have {text}",
          actor=user, link=_golf_link(game), key=f"golf-in:{game.id}:{user.id}")


@never_fails
def golf_draft_started(game):
    first = game.game_entries.order_by("draft_position").select_related("user").first()
    _post(game.group, Game.GOLF,
          f"The golf draft for {_event(game)} has started."
          + (f" {first.user.username} picks first." if first else ""),
          link=_golf_link(game), key=f"golf-draft:{game.id}", replace=True)


@never_fails
def golf_golfer_given(game, user, golfer):
    _post(game.group, Game.GOLF,
          f"You ran out of time in the draft for {_event(game)}, so you have {golfer.full_name}.",
          receiver=user, link=_golf_link(game))


@never_fails
def golf_draft_finished(game):
    _post(game.group, Game.GOLF,
          f"The golf draft for {_event(game)} is finished. The teams are set.",
          link=_golf_link(game), key=f"golf-teams:{game.id}", replace=True)


@never_fails
def golf_round_over(game, round_number, people, score):
    only = people[0] if len(people) == 1 else None
    after = f"After round {round_number} of {_event(game)},"
    par = "level par" if score == 0 else f"{score:+d}"
    _post(game.group, Game.GOLF,
          f"{after} {_names(people)} {'leads' if only else 'share the lead'} on {par}.",
          f"{after} you lead on {par}." if only else "",
          actor=only, link=_golf_link(game), key=f"golf-round:{game.id}:{round_number}")


@never_fails
def golf_missed_cuts(game, fines):
    """fines: [(user, golfers, amount)]"""
    listed = ", ".join(
        f"{user.username} {golfers} ({_money(amount)})" for user, golfers, amount in fines)
    _post(game.group, Game.GOLF, f"Missed cuts at {_event(game)}: {listed}.",
          link=_golf_link(game), key=f"golf-cut:{game.id}")


@never_fails
def golf_settled(game, winners, main_pot, golfers, picked_by, fines, rollover, rollover_to):
    """
    winners: of the main pot. golfers: who won the tournament. picked_by: who had
    them. rollover_to: who also won the rollover pot, worth rollover.
    """
    event, link = _event(game), _golf_link(game)
    only = winners[0] if len(winners) == 1 else None
    if only:
        _post(game.group, Game.GOLF,
              f"{only.username} wins the golf at {event} and takes {_money(main_pot)}.",
              f"You win the golf at {event} and take {_money(main_pot)}.",
              actor=only, link=link, key=f"golf-won:{game.id}")
    elif winners:
        _post(game.group, Game.GOLF,
              f"{_names(winners)} tie in the golf at {event} and share {_money(main_pot)}.",
              link=link, key=f"golf-won:{game.id}")
    else:
        _post(game.group, Game.GOLF,
              f"Nobody had enough golfers left at {event}, so nobody pays the entry fee.",
              link=link, key=f"golf-won:{game.id}")

    many = len(picked_by) > 1
    if not picked_by:
        text = f"Nobody picked the winner of {event}."
        if fines:
            text += f" The {_money(fines)} in fines rolls over."
    else:
        text = f"{_names(picked_by)} picked the winner of {event}, {golfers}"
        if fines:
            text += f", and {'share' if many else 'takes'} the {_money(fines)} in fines"
        text += "."
        if rollover_to:
            text += (f" {_names(rollover_to)} also "
                     f"{'share' if len(rollover_to) > 1 else 'wins'} "
                     f"the {_money(rollover)} rollover pot.")
    _post(game.group, Game.GOLF, text, link=link, key=f"golf-pot:{game.id}")


# ---------------------------------------------
# Season
# ---------------------------------------------

def _season_link(game, page="season_overall"):
    return f"{reverse(page)}?group={game.group_id}"


@never_fails
def season_created(game, user):
    text = f"started a season game, {game.name}."
    if game.draft_date:
        text += f" The draft is {_when(game.draft_date)}."
    _post(game.group, Game.SEASON, f"{user.username} has {text}", f"You have {text}",
          actor=user, link=_season_link(game), key=f"season-new:{game.id}")


@never_fails
def season_joined(game, user):
    text = f"joined the season game, {game.name}."
    _post(game.group, Game.SEASON, f"{user.username} has {text}", f"You have {text}",
          actor=user, link=_season_link(game), key=f"season-in:{game.id}:{user.id}")


@never_fails
def season_draft_started(game):
    _post(game.group, Game.SEASON, f"The draft for {game.name} has started.",
          link=reverse("season_draft", args=[game.id]), key=f"season-draft:{game.id}",
          replace=True)


@never_fails
def season_draft_finished(game):
    _post(game.group, Game.SEASON, f"The draft for {game.name} is finished. The teams are set.",
          link=_season_link(game), key=f"season-teams:{game.id}")


@never_fails
def season_leader(game, people, points):
    _leads(game.group, Game.SEASON, game.name, people, f"with {_number(points)} points",
           state=f"season:{game.id}", first=False, link=_season_link(game))


@never_fails
def season_month_won(game, month, winners, points, prize):
    """prize: what each winner gets. It is paid at the end of the season."""
    only = winners[0] if len(winners) == 1 else None
    rest = (f"{month:%B} prize in {game.name} with {_number(points)} points. "
            f"{_money(prize)}{'' if only else ' each'}, paid at the end of the season.")
    _post(game.group, Game.SEASON,
          f"{_names(winners)} {'wins' if only else 'share'} the {rest}",
          f"You win the {rest}" if only else "", actor=only,
          link=_season_link(game, "season_monthly"),
          key=f"season-month:{game.id}:{month:%Y-%m}", replace=True)


@never_fails
def season_finished(game, results):
    """results: [(user, won or lost overall)], best first."""
    best = results[0][1]
    top = [user for user, net in results if net == best]
    _post(game.group, Game.SEASON,
          f"{game.name} is over and has been paid out. {_names(top)} "
          f"{'come' if len(top) > 1 else 'comes'} out best, {_money(best)} up"
          f"{' each' if len(top) > 1 else ''}.",
          link=_season_link(game, "season_money"), key=f"season-end:{game.id}")
    for user, net in results:
        how = f"{_money(abs(net))} {'up' if net > 0 else 'down'}" if net else "level"
        _post(game.group, Game.SEASON, f"You finished {game.name} {how}.",
              receiver=user, link=_season_link(game, "season_money"),
              key=f"season-end:{game.id}:{user.id}")


# ---------------------------------------------
# Fantasy Premier League
# ---------------------------------------------

def _fantasy_link(league):
    return f"{reverse('fantasy')}?group={league.group_id}&league={league.kind}"


def _fantasy_name(league):
    return "the Fantasy draft game" if league.kind == "draft" else "the Fantasy main game"


@never_fails
def fantasy_gameweek(league, event, top, points, leaders, total):
    """
    Once a gameweek is finished. top had the best score of the week, leaders are
    top of the table. Both are users, or names of managers who aren't members.
    """
    name, link = _fantasy_name(league), _fantasy_link(league)
    week = f"the most in gameweek {event} of {name}, {_count(points, 'point')}."
    only = top[0] if len(top) == 1 and hasattr(top[0], "id") else None
    _post(league.group, Game.FANTASY, f"{_names(top)} scored {week}",
          f"You scored {week}" if only else "", actor=only, link=link,
          key=f"fantasy-week:{league.id}:{event}")
    _leads(league.group, Game.FANTASY, name, leaders, f"with {_count(total, 'point')}",
           state=f"fantasy:{league.id}", first=False, link=link)


@never_fails
def fantasy_won(league, winners, amount):
    only = winners[0] if len(winners) == 1 else None
    rest = f"{_fantasy_name(league)} and {{}} {_money(amount)}."
    _post(league.group, Game.FANTASY,
          f"{_names(winners)} {'wins' if only else 'tie at the top of'} "
          + rest.format("takes" if only else "share"),
          f"You win {rest.format('take')}" if only else "", actor=only,
          link=_fantasy_link(league), key=f"fantasy-end:{league.id}")


# ---------------------------------------------
# The group and its payments
# ---------------------------------------------

@never_fails
def group_joined(group, user):
    _post(group, Game.GROUP, f"{user.username} has joined {group.name}.",
          f"You have joined {group.name}.", actor=user,
          link=f"{reverse('index')}?group={group.id}", key=f"group-in:{group.id}:{user.id}")


@never_fails
def payment_answered(payment):
    """Only the two players know about a payment. The one who acted needs no news."""
    amount = _money(payment.amount)
    if payment.status == payment.STATUS_CANCELLED:
        text = f"{payment.payer.username} cancelled their payment of {amount} to you."
        receiver = payment.receiver
    else:
        answer = ("confirmed" if payment.status == payment.STATUS_CONFIRMED
                  else "says they didn't get")
        text = f"{payment.receiver.username} {answer} your payment of {amount}."
        receiver = payment.payer
    _post(payment.group, Game.GROUP, text, receiver=receiver,
          link=f"{reverse('index')}?group={payment.group_id}", key=f"payment:{payment.id}")
