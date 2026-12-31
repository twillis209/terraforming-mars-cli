#!/usr/bin/env python3
"""CLI for reading, playing, and creating Terraforming Mars games."""

import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
DEFAULT_BASE_URL = "https://terraforming-mars.herokuapp.com"
_PLAYER_ID = None
PLAYER_COLORS = ("red", "green", "yellow", "blue", "black", "purple",
                 "orange", "pink")
EXPANSIONS = ("corpera", "promo", "venus", "colonies", "prelude", "prelude2",
              "turmoil", "community", "ares", "moon", "pathfinders", "ceo",
              "starwars", "underworld", "deltaProject")

TOP_HELP = """Terraforming Mars CLI

Usage:
  tfm.py [--player-id ID] <command> [options]
  tfm.py help [command]

Start:
  create    Create a game and print its private player links
  status    Show game, player, and global-parameter status
  brief     Show status, hand, and pending choices together

Inspect:
  hand      List cards in hand and their current costs
  actions   Show the current waiting-for-input tree
  board     Show the map, tiles, and placement bonuses
  opts      List current choices compactly
  spaces    Explain pending placement choices
  log       Show recent game log entries
  json      Print or save the raw private player view
  card      Look up bundled card rules; no player ID needed

Play and monitor:
  do        Submit a stable, name-addressed move
  submit    Submit a raw InputResponse JSON object
  watch     Wait for a change, generation, or player input

Reading or playing an existing game requires --player-id p...
Run `tfm.py help <command>` for command options and examples."""

COMMAND_HELP = {
    "create": """Usage: tfm.py create --players N [options]

Create a game and print its homepage, spectator link, and private player links.
--players is mandatory and accepts 1–6. Defaults: Tharsis, base cards only,
no draft, no expansions, and no gameplay variants.

Options:
  --player NAME[:COLOR]  Name a seat; repeat up to N times
  --options FILE|-       Deep-merge a partial JSON config; - reads stdin
  --set PATH=VALUE       Override any create-game field; repeatable
  --dry-run              Print the complete request without creating a game

Precedence: safe defaults < --options < --player < --set.
Values in --set are JSON when possible; dotted paths address nested fields.

Examples:
  tfm.py create --players 2
  tfm.py create --players 2 --player Alice:red --player Bob:green
  tfm.py create --players 2 --set expansions.prelude=true --set board=hellas
  tfm.py create --players 3 --options /tmp/game.json --dry-run""",
    "status": """Usage: tfm.py --player-id ID status

Show generation, phase, global parameters, scores, resources, production,
tags, played cards, and multiplayer turn state.""",
    "brief": """Usage: tfm.py --player-id ID brief

Show status, cards in hand, and the current input choices in one request.""",
    "hand": """Usage: tfm.py --player-id ID hand

List cards in hand with current calculated costs and bundled rule summaries.""",
    "actions": """Usage: tfm.py --player-id ID actions [--raw]

Show the current waitingFor tree. Use --raw for its exact JSON, including
or-option indexes. This is authoritative for legal moves.""",
    "board": """Usage: tfm.py --player-id ID board

Show the hex map with occupied tiles and placement bonuses.""",
    "opts": """Usage: tfm.py --player-id ID opts

List current choices compactly. A leading ! marks an unaffordable option.""",
    "spaces": """Usage: tfm.py --player-id ID spaces

Explain a pending placement choice: tile neighbors, space bonus, and
ocean-adjacency megacredits.""",
    "log": """Usage: tfm.py --player-id ID log [N]

Show the last N game log entries. N defaults to 30.""",
    "json": """Usage: tfm.py --player-id ID json [--out FILE]

Print the raw private player view, or write it to FILE for deeper inspection.""",
    "card": """Usage: tfm.py card <name> [name ...]

Look up card cost, tags, requirements, VP, and rules in cards.json. Matching is
case-insensitive and supports an unambiguous substring. No player ID is needed.""",
    "do": """Usage: tfm.py --player-id ID do <verb> [arguments]

Submit a move by stable names instead of shifting option indexes.

Verbs:
  start CORPORATION PRELUDE PRELUDE [PROJECT ...]
                                    Choose startup cards for a Prelude game
  prelude CARD                      Play a Prelude from the current prompt
  buy [card ...]                    Buy research cards; none skips
  draft CARD [CARD ...]             Keep cards from a mandatory research draft
  pass                              Pass for this generation
  end                               End the current action turn
  heat                              Convert 8 heat to temperature
  greenery SPACE                    Convert 8 plants and place greenery
  play CARD [ti=N steel=N heat=N mc=N]  Play a project card; MC is computed
  pay [RESOURCE=N ...]              Answer a payment prompt (mc is M€)
  sp NAME                           Standard project: asteroid, aquifer,
                                    greenery, city, or power
  action CARD                       Use a blue-card action
  sell CARD [CARD ...]              Sell patents
  place SPACE                       Answer a pending placement prompt
  milestone NAME                    Claim an available milestone
  award NAME                        Fund an available award
  choose INDEX [JSON]               Raw or-index fallback

Examples:
  tfm.py --player-id p... do start Ecoline 'Power Plant' Sponsors
  tfm.py --player-id p... do prelude 'Allied Bank'
  tfm.py --player-id p... do play "Earth Catapult"
  tfm.py --player-id p... do pay steel=2 mc=7
  tfm.py --player-id p... do milestone Terraformer
  tfm.py --player-id p... do award Banker
  tfm.py --player-id p... do sp aquifer
  tfm.py --player-id p... do buy 'Sponsors' 'Power Plant'""",
    "submit": """Usage: tfm.py --player-id ID submit '<InputResponse JSON>'
       tfm.py --player-id ID submit -

Submit the exact server input object; - reads stdin. runId/requestId are added when absent,
and partial payment objects are zero-filled. Prefer `do` for normal play.

Common response shapes:
  {"type":"option"}
  {"type":"card","cards":["Name"]}
  {"type":"space","spaceId":"09"}
  {"type":"amount","amount":N}
  {"type":"or","index":N,"response":{...}}""",
    "watch": """Usage: tfm.py --player-id ID watch [options]

Wait for game progress and print new logs plus the refreshed state.

Options:
  --once             Exit after the selected trigger
  --interval S       Poll interval in seconds; default 10
  --timeout S        Total deadline in seconds; default 1800
  --on TRIGGER       change, generation, or actionable

Multiplayer defaults to actionable and returns immediately if required input is
pending. Optional inputs remain informational while watch keeps polling. Solo
defaults to change. A timeout exits with status 2.

Examples:
  tfm.py --player-id p... watch --timeout 3600
  tfm.py --player-id p... watch --once --on generation""",
}

# TileType enum from the open-source app (partial; raw number shown as fallback)
TILE_TYPES = {
    0: "greenery", 1: "ocean", 2: "city", 3: "capital", 4: "commercial",
    5: "ecological", 6: "industrial", 7: "lava", 8: "mining-area",
    9: "mining-rights", 10: "mohole", 11: "natural-preserve", 12: "nuclear",
    13: "restricted", 14: "deimos", 15: "great-dam", 16: "magnetic-shield",
}
SPACE_BONUS = {0: "Ti", 1: "St", 2: "Pl", 3: "Cd", 4: "He", 5: "Oc", 6: "Te", 7: "$$"}

CARDS_PATH = Path(__file__).resolve().parent / "cards.json"
_CARD_DB = None


def card_db():
    """cards.json as {lowercase name: [records]} (missing file -> empty db)."""
    global _CARD_DB
    if _CARD_DB is None:
        _CARD_DB = {}
        if CARDS_PATH.exists():
            for rec in json.loads(CARDS_PATH.read_text()):
                _CARD_DB.setdefault(rec["name"].lower(), []).append(rec)
    return _CARD_DB


def card_info(name):
    """Best-effort lookup: exact (case-insensitive), then unique substring."""
    db = card_db()
    recs = db.get(name.lower())
    if not recs:
        part = [k for k in db if name.lower() in k]
        if len(part) == 1:
            recs = db[part[0]]
    return recs or []


def card_metadata(card):
    """Return the bundled record for a played card, when it is unambiguous."""
    recs = card_info(card["name"])
    return recs[0] if len(recs) == 1 else None

def card_has_tag(card, wanted):
    """Whether API or bundled card metadata contains a particular tag."""
    raw_tags = card.get("tags")
    if isinstance(raw_tags, dict):
        tags = raw_tags.keys()
    elif isinstance(raw_tags, (list, tuple, set)):
        tags = raw_tags
    else:
        tags = ()
    wanted = wanted.casefold()
    for tag in tags:
        if isinstance(tag, dict):
            tag = tag.get("tag", tag.get("name", ""))
        if str(tag).casefold() == wanted:
            return True
    rec = card_metadata(card)
    return (rec is not None and
            any(str(tag).casefold() == wanted for tag in rec.get("tags", [])))



def is_active_card(card):
    """Classify a tableau card, preferring the API's type over bundled data."""
    card_type = card.get("cardType")
    if card_type is not None:
        return str(card_type).lower() == "active"
    rec = card_metadata(card)
    return rec is not None and str(rec.get("type", "")).lower() == "active"


def card_resource_text(card):
    """Format a tableau resource count, using reliable resource-like tags."""
    count = card.get("resources")
    if count is None:
        count = card.get("resourceCount", 0)
    rec = card_metadata(card)
    resource_tags = set(rec.get("tags", [])) & {"animal", "microbe"} if rec else set()
    if len(resource_tags) == 1:
        singular = next(iter(resource_tags))
        label = singular if count == 1 else singular + "s"
    else:
        label = "resource" if count == 1 else "resources"
    return f"{count} {label}"


def legal_card_actions(waiting_for):
    """Card names explicitly offered by a played-card-action prompt."""
    names = set()

    def visit(node):
        if isinstance(node, dict):
            if "action from a played card" in title_of(node).lower():
                names.update(c["name"] for c in node.get("cards", []) if c.get("name"))
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(waiting_for)
    return names


def active_card_lines(p):
    """Concise active-card lines with resources and conservative action state."""
    used = set(p.get("actionsThisGeneration") or [])
    available = legal_card_actions(p.get("waitingFor"))
    lines = []
    for card in p.get("playedCards", []):
        if not is_active_card(card):
            continue
        rec = card_metadata(card)
        has_action = ((rec is not None and "action:" in rec.get("text", "").lower())
                      or card["name"] in used or card["name"] in available)
        state = ""
        if has_action:
            if card["name"] in used:
                state = " — action used"
            elif card["name"] in available:
                state = " — action available"
            else:
                state = " — action state unknown"
        lines.append(f"  {card['name']}: {card_resource_text(card)}{state}")
    return lines


def requirement_is_in_text(rec):
    """Whether a requirement is already stated verbatim in the rules text."""
    requirement = rec.get("requirement")
    text = rec.get("text", "")
    return bool(requirement and requirement.casefold() in text.casefold())


def card_line(rec):
    bits = [rec["type"]]
    tags = [t for t in rec.get("tags", []) if t != rec["type"]]
    if tags:
        bits.append("/".join(tags))
    if rec.get("requirement") and not requirement_is_in_text(rec):
        bits.append(f"req {rec['requirement']}")
    if rec.get("vp"):
        bits.append(f"VP {rec['vp']}")
    return f"[{', '.join(bits)}] {rec['text']}"


def card_rules(card):
    """Bundled one-line rules text for an API card, or a clean fallback."""
    recs = card_info(card["name"])
    return card_line(recs[0]) if recs else "(rules unavailable)"


def api_card_notes(card):
    """Render API-provided disabled/warning fields without interpreting them."""
    notes = []
    if card.get("isDisabled"):
        notes.append("API disabled")

    def readable(value):
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            for key in ("message", "title", "text"):
                if value.get(key):
                    return readable(value[key])
            return json.dumps(value, sort_keys=True)
        if isinstance(value, list):
            return "; ".join(filter(None, (readable(v) for v in value)))
        return str(value) if value is not None else ""

    for key in ("warning", "warnings"):
        if key in card:
            text = readable(card[key])
            if text:
                notes.append(f"API warning: {text}")
    return notes


def legal_project_cards(waiting_for):
    """Return names from the server's play-project-card input, or None.

    None deliberately differs from an empty set: during payment, placement, and
    other follow-up inputs there is no project-card input, so hand legality is
    unknown rather than universally false.  Traverse nested values for
    compatibility with both current wrappers and older flat input shapes.
    """
    found = None

    def visit(node):
        nonlocal found
        if found is not None:
            return
        if isinstance(node, dict):
            if "play project card" in title_of(node).lower() and "cards" in node:
                found = {c["name"] for c in node.get("cards") or [] if c.get("name")}
                return
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for option in node:
                visit(option)

    visit(waiting_for)
    return found


def card_payment_capacity(p, card, rec):
    """Eligible MC/steel/titanium value, or None when it cannot be trusted."""
    cost = card.get("calculatedCost")
    if not isinstance(cost, (int, float)) or rec is None:
        return None
    tags = {str(tag).lower() for tag in rec.get("tags", [])}
    capacity = p.get("megaCredits", 0)
    if "building" in tags:
        capacity += p.get("steel", 0) * p.get("steelValue", 2)
    if "space" in tags:
        capacity += p.get("titanium", 0) * p.get("titaniumValue", 3)
    return capacity


def unavailable_card_reason(card, p, legal_names):
    """Conservative reason for a hand card omitted by a legal card input."""
    if legal_names is None or card["name"] in legal_names:
        return None
    notes = api_card_notes(card)
    if notes:
        return "; ".join(notes)
    recs = card_info(card["name"])
    rec = recs[0] if recs else None
    capacity = card_payment_capacity(p, card, rec)
    cost = card.get("calculatedCost")
    if capacity is not None and cost > capacity:
        return f"unaffordable (cost {cost}, eligible payment capacity {capacity})"
    if rec and rec.get("requirement"):
        return f"requires {rec['requirement']}"
    return "not currently playable"



GET_ATTEMPTS = 3
GET_RETRY_DELAY = 0.25
TRANSIENT_HTTP_CODES = {408, 425, 429, 500, 502, 503, 504}


class TransportError(Exception):
    """Concise network failure suitable for CLI output."""


def transport_detail(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code} {error.reason}"
    if isinstance(error, urllib.error.URLError):
        return str(error.reason)
    return str(error) or error.__class__.__name__


def fetch_from(base_url, path, request_timeout=30, **params):
    """Fetch JSON with a small, bounded retry for safe GET requests."""
    url = f"{base_url}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "tfm-trainer/1.0"})
    deadline = time.monotonic() + request_timeout
    for attempt in range(1, GET_ATTEMPTS + 1):
        try:
            attempts_left = GET_ATTEMPTS - attempt + 1
            remaining = max(0.001, deadline - time.monotonic())
            with urllib.request.urlopen(req, timeout=remaining / attempts_left) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as error:
            if error.code not in TRANSIENT_HTTP_CODES:
                raise TransportError(f"GET {path} failed: {transport_detail(error)}") from None
            failure = error
        except (urllib.error.URLError, TimeoutError, OSError,
                http.client.HTTPException) as error:
            failure = error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise TransportError(f"GET {path} returned invalid JSON: {error}") from None
        if attempt == GET_ATTEMPTS or time.monotonic() >= deadline:
            raise TransportError(
                f"GET {path} failed after {attempt} attempt(s): {transport_detail(failure)}"
            ) from None
        pause = min(GET_RETRY_DELAY * attempt, max(0, deadline - time.monotonic()))
        if pause:
            time.sleep(pause)


def base_url():
    """Server URL: TFM_BASE_URL, else config.json, else the public Heroku app."""
    override = os.environ.get("TFM_BASE_URL")
    if override:
        return override.rstrip("/")
    if not CONFIG_PATH.exists():
        return DEFAULT_BASE_URL
    config = json.loads(CONFIG_PATH.read_text())
    return config.get("base_url", DEFAULT_BASE_URL).rstrip("/")


def current_player_id():
    """Player credential supplied for this invocation."""
    if not _PLAYER_ID:
        sys.exit("Missing --player-id <p...> for this network command")
    return _PLAYER_ID




def fetch(path, request_timeout=30, **params):
    return fetch_from(base_url(), path, request_timeout=request_timeout, **params)

def default_game_config(player_count):
    """Conservative create-game request: base cards, Tharsis, no variants."""
    players = [
        {
            "name": "You" if player_count == 1 else f"Player {index + 1}",
            "color": PLAYER_COLORS[index],
            "beginner": False,
            "handicap": 0,
            "first": index == 0,
        }
        for index in range(player_count)
    ]
    return {
        "players": players,
        "expansions": {name: False for name in EXPANSIONS},
        "board": "tharsis",
        "seed": 0.5,
        "randomFirstPlayer": False,
        "undoOption": False,
        "showTimers": True,
        "fastModeOption": False,
        "showVP": "yours",
        "showOtherPlayersVP": False,  # the older servers' name for it
        "aresExtremeVariant": False,
        "politicalAgendasExtension": "Standard",
        "solarPhaseOption": False,
        "removeNegativeGlobalEventsOption": False,
        "modularMA": False,
        "draftVariant": False,
        "initialDraft": False,
        "preludeDraftVariant": False,
        "ceosDraftVariant": False,
        "startingCorporations": 2,
        "shuffleMapOption": False,
        "randomMA": "No randomization",
        "includeFanMA": False,
        "soloTR": False,
        "customCorporationsList": [],
        "bannedCards": [],
        "includedCards": [],
        "customColoniesList": [],
        "customPreludes": [],
        "requiresMoonTrackCompletion": False,
        "requiresVenusTrackCompletion": False,
        "moonStandardProjectVariant": False,
        "moonStandardProjectVariant1": False,
        "altVenusBoard": False,
        "twoCorpsVariant": False,
        "customCeos": [],
        "startingCeos": 3,
        "startingPreludes": 4,
    }


def merge_dict(base, override):
    """Recursively merge JSON objects; arrays and scalar values replace."""
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_dict(base[key], value)
        else:
            base[key] = value
    return base


def set_game_option(config, expression):
    """Apply a dotted PATH=VALUE override, parsing VALUE as JSON when possible."""
    if "=" not in expression:
        sys.exit("--set requires PATH=VALUE")
    path, raw_value = expression.split("=", 1)
    keys = path.split(".")
    if not path or any(not key for key in keys):
        sys.exit(f"Invalid --set path: {path!r}")
    try:
        value = json.loads(raw_value)
    except json.JSONDecodeError:
        value = raw_value
    target = config
    for key in keys[:-1]:
        child = target.get(key)
        if child is None:
            child = {}
            target[key] = child
        if not isinstance(child, dict):
            sys.exit(f"Cannot set {path!r}: {key!r} is not an object")
        target = child
    target[keys[-1]] = value


def create_player(spec, index):
    """Parse NAME[:COLOR], a JSON player object, or an unspecified seat."""
    player = {}
    if spec is None:
        pass
    elif spec.lstrip().startswith("{"):
        try:
            player = json.loads(spec)
        except json.JSONDecodeError as error:
            sys.exit(f"Invalid --player JSON: {error}")
        if not isinstance(player, dict):
            sys.exit("--player JSON must be an object")
    else:
        name = spec
        prefix, separator, suffix = spec.rpartition(":")
        if separator and suffix in PLAYER_COLORS:
            name, player["color"] = prefix, suffix
        player["name"] = name
    defaults = {
        "name": "You" if index == 0 else f"Player {index + 1}",
        "color": PLAYER_COLORS[index],
        "beginner": False,
        "handicap": 0,
        "first": False,
    }
    defaults.update(player)
    return defaults


def validate_game_config(config, player_count):
    """Validate participant invariants while leaving game options extensible."""
    players = config.get("players")
    if not isinstance(players, list) or len(players) != player_count:
        sys.exit(f"Game config must contain exactly {player_count} players")
    normalized = []
    for index, player in enumerate(players):
        if not isinstance(player, dict):
            sys.exit(f"Player {index + 1} must be a JSON object")
        player = create_player(json.dumps(player), index)
        if not isinstance(player["name"], str) or not player["name"].strip():
            sys.exit(f"Player {index + 1} needs a nonempty name")
        if player["color"] not in PLAYER_COLORS:
            sys.exit(f"Player {index + 1} has invalid color {player['color']!r}")
        if not isinstance(player["beginner"], bool):
            sys.exit(f"Player {index + 1} beginner must be true or false")
        if not isinstance(player["handicap"], (int, float)):
            sys.exit(f"Player {index + 1} handicap must be numeric")
        if not isinstance(player["first"], bool):
            sys.exit(f"Player {index + 1} first must be true or false")
        normalized.append(player)
    colors = [player["color"] for player in normalized]
    if len(colors) != len(set(colors)):
        sys.exit("Player colors must be unique")
    first = [player for player in normalized if player["first"]]
    if not first:
        normalized[0]["first"] = True
    elif len(first) > 1:
        sys.exit("Exactly one player may have first=true")
    expansions = config.get("expansions")
    if not isinstance(expansions, dict):
        sys.exit("Game config expansions must be a JSON object")
    for expansion in EXPANSIONS:
        expansions.setdefault(expansion, False)
    if not isinstance(config.get("board"), str) or not config["board"]:
        sys.exit("Game config needs a board name")
    # Servers since upstream c1f05256 (2026-10-21) read `boards` (one is picked
    # at random); older servers read `board`. Send both so either works.
    boards = config.get("boards")
    if boards is None:
        config["boards"] = [config["board"]]
    elif (not isinstance(boards, list) or not boards
          or not all(isinstance(name, str) and name for name in boards)):
        sys.exit("Game config boards must be a nonempty list of board names")
    else:
        config["board"] = boards[0]
    config["players"] = normalized
    return config


def _parse_create_args(args):
    """Build a create-game request from conservative defaults plus overrides."""
    player_count = None
    options_file = None
    player_specs = []
    overrides = []
    dry_run = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--players", "--player", "--options", "--set"):
            if index + 1 >= len(args):
                sys.exit(f"{arg} requires a value")
            value = args[index + 1]
            index += 2
            if arg == "--players":
                try:
                    player_count = int(value)
                except ValueError:
                    sys.exit("--players must be an integer from 1 to 6")
            elif arg == "--player":
                player_specs.append(value)
            elif arg == "--options":
                if options_file is not None:
                    sys.exit("--options may be supplied only once")
                options_file = value
            else:
                overrides.append(value)
        elif arg == "--dry-run":
            dry_run = True
            index += 1
        else:
            sys.exit(f"Unknown create option: {arg}")
    if player_count is None:
        sys.exit("create requires --players N (1 to 6)")
    if not 1 <= player_count <= 6:
        sys.exit("--players must be an integer from 1 to 6")
    if len(player_specs) > player_count:
        sys.exit("More --player entries were supplied than --players")

    config = default_game_config(player_count)
    if options_file is not None:
        try:
            text = sys.stdin.read() if options_file == "-" else Path(options_file).read_text()
            file_options = json.loads(text)
        except (OSError, json.JSONDecodeError) as error:
            sys.exit(f"Could not read --options: {error}")
        if not isinstance(file_options, dict):
            sys.exit("--options must contain a JSON object")
        merge_dict(config, file_options)
    if player_specs:
        config["players"] = [
            create_player(player_specs[index] if index < len(player_specs) else None,
                          index)
            for index in range(player_count)
        ]
    for expression in overrides:
        set_game_option(config, expression)
    return validate_game_config(config, player_count), dry_run

def parse_create_args(args):
    """Parse create options and attach the relevant help route to errors."""
    try:
        return _parse_create_args(args)
    except SystemExit as error:
        raise SystemExit(f"{error}\nRun: tfm.py help create") from None


def cmd_create(args):
    """Create a game through the same API used by the browser form."""
    config, dry_run = parse_create_args(args)
    if dry_run:
        print(json.dumps(config, indent=2))
        return config
    url = f"{base_url()}/api/creategame"
    request = urllib.request.Request(
        url,
        data=json.dumps(config).encode(),
        headers={"User-Agent": "tfm-trainer/1.0", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as error:
        detail = error.read().decode().strip()
        sys.exit(f"Game creation failed ({error.code}): {detail or error.reason}")
    except urllib.error.URLError as error:
        sys.exit(f"Game creation failed: {error.reason}")
    try:
        game = json.loads(text)
    except json.JSONDecodeError:
        sys.exit(f"Game creation returned invalid JSON: {text}")
    if not isinstance(game, dict) or not isinstance(game.get("players"), list) or not game.get("id"):
        sys.exit(f"Game creation returned an invalid game model: {text}")
    server = base_url()
    print(f"Created {game.get('name', 'game')} [{game['id']}]")
    print(f"Game: {server}/game?id={game['id']}")
    if game.get("spectatorId"):
        print(f"Spectator: {server}/spectator?id={game['spectatorId']}")
    print("Players:")
    for player in game["players"]:
        print(f"  {player.get('name', '?')} ({player.get('color', '?')}): "
              f"{server}/player?id={player.get('id', '?')}")
    return game


def normalize(raw):
    """Flatten the current-upstream player view (game/thisPlayer nesting,
    lowercase 'megacredits', tableau instead of playedCards) into the flat
    older-fork shape the rest of the script consumes. Older forks pass through."""
    if "thisPlayer" not in raw:
        return raw
    tp, game = raw["thisPlayer"], raw["game"]
    p = dict(game)
    p.update(tp)
    p.update({k: v for k, v in raw.items() if k not in ("thisPlayer", "game")})
    p["megaCredits"] = tp.get("megacredits", 0)
    p["megaCreditProduction"] = tp.get("megacreditProduction", 0)
    corps = raw.get("pickedCorporationCard", [])
    corp_names = {c["name"] for c in corps}
    tableau = tp.get("tableau", [])
    tableau_names = {c["name"] for c in tableau}
    p["corporationCards"] = corps
    p["_pickedCorporationApplied"] = bool(corp_names & tableau_names)
    p["playedCards"] = [c for c in tableau if c["name"] not in corp_names]
    if isinstance(tp.get("tags"), dict):  # new model: {tag: count}
        p["tags"] = [{"tag": k, "count": v} for k, v in tp["tags"].items()]
    return p


# Upstream BoardBuilder STANDARD_TILES_PER_ROW: spaces per row, top to bottom.
TILES_PER_ROW = (5, 6, 7, 8, 9, 8, 7, 6, 5)


def add_space_coordinates(spaces):
    """Newer servers omit space x/y; rebuild them as upstream BoardBuilder does
    (ids in row order, x offset = longest row - row length). No-op when present."""
    board = sorted((s for s in spaces or [] if s.get("spaceType") != "colony"),
                   key=lambda s: s["id"])
    if not board or all("x" in s and "y" in s for s in board):
        return
    if len(board) != sum(TILES_PER_ROW):
        return  # unknown board shape: leave as is
    widest, it = max(TILES_PER_ROW), iter(board)
    for y, n in enumerate(TILES_PER_ROW):
        for i in range(n):
            space = next(it)
            space["x"], space["y"] = widest - n + i, y


def player_view(raw):
    """A raw /api/player (or accepted-submit) body in the shape the CLI and bot use."""
    p = normalize(raw)
    add_space_coordinates(p.get("spaces"))
    return p


def get_player(player_id=None, request_timeout=30):
    return player_view(fetch("/api/player", request_timeout=request_timeout,
                             id=player_id or current_player_id()))


# All 13 spendable-resource keys; the server's isPayment() requires every key
# to be present (upstream src/common/inputs/Payment.ts).
PAYMENT_KEYS = ("megacredits", "steel", "titanium", "heat", "plants",
                "microbes", "floaters", "lunaArchivesScience", "spireScience",
                "seeds", "auroraiData", "graphene", "kuiperAsteroids")


def fill_payments(node):
    """Recursively expand partial payment dicts with zero-filled keys."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "payment" and isinstance(v, dict):
                node[k] = {key: v.get(key, 0) for key in PAYMENT_KEYS}
            else:
                fill_payments(v)
    elif isinstance(node, list):
        for item in node:
            fill_payments(item)
    return node


def title_of(node):
    """Render a plain or current-upstream structured input title."""
    title = node.get("title", "")
    if not isinstance(title, dict):
        return title if isinstance(title, str) else str(title)
    message = title.get("message")
    if not isinstance(message, str):
        return str(title)
    data = title.get("data")
    if not isinstance(data, (list, tuple)):
        return message
    for i, item in enumerate(data):
        value = item.get("value", "?") if isinstance(item, dict) else item
        if isinstance(value, list):
            value = ", ".join(str(part) for part in value)
        message = message.replace(f"${{{i}}}", str(value))
    return message



def is_played_card_action(node):
    """Whether these cards select an action, rather than a card to play."""
    return (node.get("type") == "card" and
            (node.get("selectBlueCardAction") is True or
             title_of(node).strip().casefold() ==
             "perform an action from a played card"))


def payment_summary(node, p):
    """One-line live payment requirements suitable for copying into do pay."""
    if node.get("type") != "payment":
        return ""
    options = node.get("paymentOptions")
    options = options if isinstance(options, dict) else {}
    resources = ["megacredits"]
    resources.extend(key for key in PAYMENT_KEYS[1:] if options.get(key) is True)
    if (options.get("lunaTradeFederationTitanium") is True and
            "titanium" not in resources):
        resources.append("titanium")

    def holding(key):
        if key in node:
            return node[key]
        if p is None:
            return "?"
        if key == "megacredits":
            return p.get("megaCredits", p.get("megacredits", "?"))
        return p.get(key, "?")

    def value(key):
        defaults = {
            "megacredits": 1, "steel": 2, "titanium": 3, "heat": 1,
            "plants": 3, "microbes": 2, "floaters": 3,
            "lunaArchivesScience": 1, "spireScience": 2, "seeds": 5,
            "auroraiData": 3, "graphene": 4, "kuiperAsteroids": 1,
        }
        if key in ("steel", "titanium") and p is not None:
            value_key = key + "Value"
            if value_key in p:
                resource_value = p[value_key]
                if (key == "titanium" and
                        options.get("titanium") is not True and
                        options.get("lunaTradeFederationTitanium") is True):
                    return resource_value - 1
                return resource_value
        return defaults[key]

    labels = {"megacredits": "mc"}
    choices = ", ".join(
        f"{labels.get(key, key)} (have {holding(key)}, value {value(key)} MC)"
        for key in resources)
    return f"payment: {node.get('amount', '?')} MC required; {choices}"


def is_research_purchase(node):
    """Whether card choices are bought during a generation's research phase."""
    title = title_of(node).strip().casefold()
    upstream = (title in ("select card(s) to buy", "you cannot afford any cards") or
                (title.startswith("select up to ") and title.endswith(" card(s) to buy")))
    legacy = title.startswith("research") and "buy" in title
    return node.get("type") == "card" and (upstream or legacy)


def is_startup_purchase(node):
    """Whether card choices are the projects bought during game setup."""
    return (node.get("type") == "card" and
            title_of(node).strip().casefold() == "select initial cards to buy")

def is_prelude_play(node):
    """Whether cards select the Prelude to play, including later card effects."""
    return (node.get("type") == "card" and
            title_of(node).strip().casefold() == "select prelude card to play")


def startup_purchase_price(wf, p):
    """Return an authoritative setup card price, or None when corp-dependent."""
    if wf.get("type") == "initialCards":
        corporation = next(
            (option for option in wf.get("options") or []
             if title_of(option).strip().casefold() == "select corporation"), {})
        cards = corporation.get("cards") or []
        prices = [card.get("cardCost") for card in cards]
        if cards and all(isinstance(price, (int, float)) for price in prices):
            unique = set(prices)
            if len(unique) == 1:
                return unique.pop()
        return None
    price = wf.get("cardCost", p.get("cardCost") if p is not None else None)
    return price if isinstance(price, (int, float)) else None


def choice_cost(node, card, startup_price=None):
    """Label a card choice with the cost or rules relevant to that choice."""
    if is_played_card_action(node):
        return card_rules(card)
    cost = card.get("calculatedCost")
    if is_research_purchase(node):
        later = f"; later play {cost} MC" if cost is not None else ""
        return f"buy 3 MC{later}"
    if is_startup_purchase(node):
        price = (f"{startup_price} MC" if startup_price is not None else
                 "price corporation-dependent")
        later = f"; later play {cost} MC" if cost is not None else ""
        return f"buy {price}{later}"
    if cost is None:
        return ""
    label = "play cost" if "play project card" in title_of(node).casefold() else "cost"
    return f"{label} {cost} MC"


def opt_lines(wf, p=None):
    """Compact rendering of a waitingFor tree: numbered options with inline
    card names / space ids, so one submit round-trip shows all legal moves.
    Given the player view p, play/standard-project entries costing more than
    p can pay are marked '!' (e.g. 'Asteroid:SP(14!)')."""
    startup_price = startup_purchase_price(wf, p)

    def names(node, budget=None):
        return ", ".join(
            f"{c['name']}({choice_cost(node, c, startup_price)}"
            + ("!" if budget is not None and isinstance(c.get("calculatedCost"), int)
               and c["calculatedCost"] > budget else "") + ")"
            for c in node["cards"])

    lines = [f"{title_of(wf)}"]
    summary = payment_summary(wf, p)
    if summary:
        lines[0] += f" [{summary}]"
    if wf.get("cards"):
        lines[0] += f" [{names(wf)}]"
    if wf.get("spaces"):
        lines[0] += f" spaces={','.join(wf['spaces'])}"
    for i, o in enumerate(wf.get("options") or []):
        line = f"  {i}: {title_of(o)}"
        summary = payment_summary(o, p)
        if summary:
            line += f" [{summary}]"
        if o.get("cards"):
            budget = None
            if p is not None:
                t = title_of(o).lower()
                if "play project card" in t:  # steel/ti may cover part of it; upper bound
                    budget = (p["megaCredits"] + p["steel"] * p.get("steelValue", 2)
                              + p["titanium"] * p.get("titaniumValue", 3))
                elif "standard project" in t:
                    budget = p["megaCredits"]
            line += f" [{names(o, budget)}]"
        if o.get("spaces"):
            line += f" spaces={','.join(o['spaces'])}"
        lines.append(line)
    return lines


def card_text_lines(names):
    """One rules-text line per card name, for annotating card-select prompts."""
    lines = []
    for n in names:
        recs = card_info(n)
        lines.append(f"  {n}: " + (card_line(recs[0]) if recs else "(not in cards.json)"))
    return lines


def annotated_card_lines(cards):
    """One bundled rules line per card-select choice, including API notices."""
    lines = []
    for card in cards:
        notices = api_card_notes(card)
        suffix = f" — {'; '.join(notices)}" if notices else ""
        lines.append(f"  {card['name']}: {card_rules(card)}{suffix}")
    return lines


def no_input_message(p):
    """Explain a missing input without confusing a multiplayer wait with game end."""
    if p.get("phase") == "end":
        return "Game over."
    selected_color = p.get("color")
    active_opponents = [
        player.get("name") or player.get("color", "another player")
        for player in p.get("players", [])
        if player.get("isActive") and player.get("color") != selected_color
    ]
    if active_opponents:
        return "Waiting for active player: " + ", ".join(active_opponents) + "."
    if len(p.get("players", [])) > 1:
        return "Waiting for other players or startup resolution."
    return "Waiting for game resolution."



def unresolved_startup_result(body, p):
    """Whether an accepted simultaneous startup choice is still pending."""
    if body.get("type") != "initialCards":
        return False
    if "_pickedCorporationApplied" in p:
        return not p["_pickedCorporationApplied"]
    return not p.get("corporationCards")


@dataclass
class SubmitResult:
    """Outcome of submit_response. status: accepted | rejected | unknown.
    player is the decoded new player view when accepted and decodable."""
    status: str
    message: str
    player: dict = None


def submit_response(body, pre=None):
    """POST an InputResponse without printing or exiting (library use).
    pre = already-fetched player view, used for runId/requestId."""
    body = fill_payments(body)
    pid = current_player_id()
    pre = pre or get_player()
    if "runId" not in body and pre.get("runId"):
        body["runId"] = pre["runId"]
    # Current upstream rejects responses whose requestId doesn't match the
    # pending input ("This page is out of date"); older servers ignore it.
    if "requestId" not in body and pre.get("requestId"):
        body["requestId"] = pre["requestId"]
    url = f"{base_url()}/player/input?id={urllib.parse.quote(pid)}"
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"User-Agent": "tfm-trainer/1.0", "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            response_text = resp.read().decode()
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode())
        except Exception:
            err = {"message": str(e)}
        message = err.get("message", err) if isinstance(err, dict) else err
        return SubmitResult("rejected", str(message))
    except (urllib.error.URLError, TimeoutError, OSError,
            http.client.HTTPException) as error:
        return SubmitResult("unknown",
                            f"submission transport failed: {transport_detail(error)}")
    try:
        return SubmitResult("accepted", "", player_view(json.loads(response_text)))
    except json.JSONDecodeError as error:
        return SubmitResult("accepted", f"response could not be decoded: {error}")


def post_move(body, quiet=False, pre=None):
    """POST an InputResponse; on success print state + new log + next options
    (space prompts annotated). pre = already-fetched player view, saves a fetch."""
    pid = current_player_id()
    pre = pre or get_player()
    gen = pre["generation"]
    log_seen = len(fetch("/api/game/logs", id=pid, generation=gen))
    result = submit_response(body, pre=pre)
    if result.status == "rejected":
        print(f"REJECTED: {result.message}")
        sys.exit(1)
    if result.status == "unknown":
        print(f"UNKNOWN: {result.message}")
        print("Refresh game state before deciding whether to retry; the move may have been accepted.")
        sys.exit(2)
    p = result.player
    if p is None:
        print(f"ACCEPTED, but the {result.message}")
        print("Refresh game state before submitting another move.")
        return pre
    try:
        entries = fetch("/api/game/logs", id=pid, generation=p["generation"])
    except TransportError as error:
        print(f"  [warn] move accepted, but log refresh failed: {error}")
    else:
        for entry in entries[log_seen if p["generation"] == gen else 0:]:
            print("  | " + format_log_entry(entry))
    if unresolved_startup_result(body, p):
        print("ACCEPTED: startup selection submitted; corporation and resources "
              "are not resolved yet.")
        print("next: " + no_input_message(p))
        return p
    print("OK  " + state_line(p))
    wf = p.get("waitingFor")
    if not wf:
        print("next: " + no_input_message(p))
    elif not quiet:
        label = "Optional input (non-actionable)" if is_optional_input(wf) else "next"
        print(label + ": " + "\n".join(opt_lines(wf, p)))
        if wf.get("spaces"):
            print("\n".join(space_lines(p, wf["spaces"])))
        if wf.get("cards"):  # research buy etc: show rules text inline
            print("\n".join(card_text_lines(c["name"] for c in wf["cards"])))
        if is_optional_input(wf):
            print("next: Waiting for mandatory input.")
    return p


def cmd_submit(arg):
    text = sys.stdin.read() if arg == "-" else arg
    post_move(json.loads(text))


def find_option(wf, *keywords):
    """Index of the or-option whose title contains all keywords (case-insensitive)."""
    for i, o in enumerate(wf.get("options") or []):
        t = title_of(o).lower()
        if all(k in t for k in keywords):
            return i, o
    sys.exit(f"no current option matching {keywords}; run: tfm.py opts")


def match_card(cards, name):
    name = name.lower()
    exact = [c["name"] for c in cards if c["name"].lower() == name]
    if exact:
        return exact[0]
    part = [c["name"] for c in cards if name in c["name"].lower()]
    if len(part) == 1:
        return part[0]
    sys.exit(f"card '{name}' matches {part or 'nothing'} in {[c['name'] for c in cards]}")


def validated_card_names(prompt, args, verb):
    """Canonicalize selected card names and enforce a card prompt's bounds."""
    cards = prompt.get("cards") or []
    selected = []
    for arg in args:
        for query in arg.split(","):
            name = match_card(cards, query)
            if name in selected:
                sys.exit(f"do {verb}: card '{name}' was selected more than once")
            card = next(card for card in cards if card["name"] == name)
            if card.get("isDisabled"):
                sys.exit(f"do {verb}: card '{name}' is disabled")
            selected.append(name)

    minimum, maximum = prompt.get("min"), prompt.get("max")
    if isinstance(minimum, int) and len(selected) < minimum:
        sys.exit(f"do {verb}: prompt requires at least {minimum} card(s)")
    if isinstance(maximum, int) and len(selected) > maximum:
        sys.exit(f"do {verb}: prompt allows at most {maximum} card(s)")
    return selected


def match_name(names, name, kind="choice"):
    """Case-insensitive exact or unambiguous substring match."""
    query = name.lower()
    exact = [candidate for candidate in names if candidate.lower() == query]
    if exact:
        return exact[0]
    partial = [candidate for candidate in names if query in candidate.lower()]
    if len(partial) == 1:
        return partial[0]
    sys.exit(f"{kind} '{name}' matches {partial or 'nothing'} in {names}")


def or_response(path, response):
    """Wrap a leaf response for each selected index in an OrOptions path."""
    for index in reversed(path):
        response = {"type": "or", "index": index, "response": response}
    return response


def direct_choose_response(wf, index, response):
    """Apply an explicit response to the current outer OrOptions index."""
    options = wf.get("options") or []
    if wf.get("type") != "or":
        sys.exit(f"not an or-option prompt: {title_of(wf)}")
    if index < 0 or index >= len(options):
        sys.exit(f"choice index {index} is outside 0..{len(options) - 1}")
    return or_response([index], response)


def initial_card_responses(wf, queries):
    """Partition named startup selections among the server's offered groups."""
    options = wf.get("options") or []
    groups = []
    for option in options:
        if option.get("type") != "card":
            sys.exit(f"do start: unsupported initial option: {title_of(option)}")
        names = [card.get("name") for card in option.get("cards") or []]
        if not all(isinstance(name, str) for name in names):
            sys.exit(f"do start: malformed card choices for {title_of(option)}")
        groups.append((option, names, []))

    selected = set()
    for query_index, raw_query in enumerate(queries):
        query = raw_query.casefold()
        # The command's first argument is the corporation; remaining names are
        # partitioned across every other startup group, independent of order.
        eligible = range(min(1, len(groups))) if query_index == 0 \
            else range(1, len(groups))
        exact = [(group, name) for group in eligible
                 for name in groups[group][1] if name.casefold() == query]
        candidates = exact or [
            (group, name) for group in eligible
            for name in groups[group][1] if query in name.casefold()
        ]
        if len(candidates) != 1:
            matches = [name for _, name in candidates]
            description = matches or "nothing"
            sys.exit(f"do start: card '{raw_query}' matches {description}")
        group, name = candidates[0]
        identity = (group, name.casefold())
        if identity in selected:
            sys.exit(f"do start: card '{name}' was selected more than once")
        selected.add(identity)
        groups[group][2].append(name)

    responses = []
    for option, _, names in groups:
        minimum, maximum = option.get("min"), option.get("max")
        title = title_of(option) or "initial card option"
        if minimum is not None and len(names) < minimum:
            noun = "card" if minimum == 1 else "cards"
            if maximum == minimum:
                sys.exit(f"do start: {title} requires exactly {minimum} {noun}")
            sys.exit(f"do start: {title} requires at least {minimum} {noun}")
        if maximum is not None and len(names) > maximum:
            noun = "card" if maximum == 1 else "cards"
            if minimum == maximum:
                sys.exit(f"do start: {title} requires exactly {maximum} {noun}")
            sys.exit(f"do start: {title} allows at most {maximum} {noun}")
        responses.append({"type": "card", "cards": names})
    return responses


def choose_response(wf, index, response):
    """Resolve transparent singleton OrOptions around a user-selected option."""
    path = []
    node = wf
    while node.get("type") == "or" and len(node.get("options") or []) == 1 \
            and node["options"][0].get("type") == "or":
        path.append(0)
        node = node["options"][0]
    options = node.get("options") or []
    if node.get("type") != "or":
        sys.exit(f"not an or-option prompt: {title_of(node)}")
    if index < 0 or index >= len(options):
        sys.exit(f"choice index {index} is outside 0..{len(options) - 1}")
    path.append(index)
    selected = options[index]
    while selected.get("type") == "or" and len(selected.get("options") or []) == 1:
        path.append(0)
        selected = selected["options"][0]
    return or_response(path, response)


def nested_named_response(wf, group_keywords, name, kind):
    """Select a named option from a name-bearing nested OrOptions group."""
    group_index, group = find_option(wf, *group_keywords)
    if group.get("type") != "or" or not group.get("options"):
        sys.exit(f"current {kind} option has no named choices; run: tfm.py opts")
    titles = [title_of(option) for option in group["options"]]
    selected = match_name(titles, name, kind)
    selected_index = titles.index(selected)
    return or_response([group_index, selected_index], {"type": "option"})


PAYMENT_ALIASES = {
    "mc": "megacredits", "m€": "megacredits", "megacredit": "megacredits",
    "megacredits": "megacredits", "ti": "titanium",
}


def parse_payment(args, prompt):
    """Parse RESOURCE=N tokens and validate them against a payment prompt."""
    canonical = {key.lower(): key for key in PAYMENT_KEYS}
    payment = {}
    for arg in args:
        if arg.count("=") != 1:
            sys.exit(f"do pay: malformed resource value '{arg}' (expected RESOURCE=N)")
        raw_key, raw_value = arg.split("=", 1)
        key = PAYMENT_ALIASES.get(raw_key.lower(), canonical.get(raw_key.lower()))
        if key is None:
            sys.exit(f"do pay: unsupported resource '{raw_key}'")
        if key in payment:
            sys.exit(f"do pay: duplicate resource '{raw_key}'")
        try:
            value = int(raw_value)
        except ValueError:
            sys.exit(f"do pay: value for {raw_key} must be a non-negative integer")
        if value < 0:
            sys.exit(f"do pay: value for {raw_key} must be a non-negative integer")
        payment[key] = value

    options = prompt.get("paymentOptions")
    if isinstance(options, dict):
        for key, value in payment.items():
            allowed = key == "megacredits" or options.get(key) is True
            if key == "titanium":
                allowed = allowed or options.get("lunaTradeFederationTitanium") is True
            if value and not allowed:
                sys.exit(f"do pay: resource '{key}' is not supported by this payment prompt")
    return {key: payment.get(key, 0) for key in PAYMENT_KEYS}


def cmd_do(argv):
    """Name-addressed moves; resolves or-option indexes at submit time so
    index churn between actions can't cause misfires. See main() for verbs."""
    verb, rest = argv[0], argv[1:]
    verbs = ("start", "prelude", "buy", "draft", "place", "pass", "end",
             "heat", "greenery", "play", "pay", "sp", "action", "sell",
             "milestone", "award", "choose")
    if verb not in verbs:
        sys.exit("verbs: " + " ".join(verbs))
    if verb not in ("buy", "pass", "end", "heat", "pay") and not rest:
        sys.exit(f"do {verb}: missing argument (run: tfm.py help do)")
    p = get_player()
    wf = p.get("waitingFor")
    if not wf:
        sys.exit(no_input_message(p))

    def submit(body):
        return post_move(body, pre=p)

    def pay(cost, overrides, card=None):
        alias = {"mc": "megacredits", "ti": "titanium"}
        payment = {}
        for arg in overrides:
            key, value = arg.split("=")
            payment[alias.get(key, key)] = int(value)
        titanium_value = p["titaniumValue"] if "titaniumValue" in p else 3
        standard_payment = p.get("standardProjectCanPayWith")
        full_titanium_value = (
            card is not None and card_has_tag(card, "space") or
            isinstance(standard_payment, dict) and
            standard_payment.get("titanium") is True)
        if card is not None and not full_titanium_value:
            titanium_value -= 1
        rate = {"steel": p["steelValue"] if "steelValue" in p else 2,
                "titanium": titanium_value, "heat": 1, "plants": 3}
        if "megacredits" not in payment:
            payment["megacredits"] = max(
                0, cost - sum(rate.get(key, 0) * value for key, value in payment.items()))
        available_mc = p.get("megaCredits", 0)
        if payment["megacredits"] > available_mc:
            name = card.get("name", "card") if card is not None else "card"
            sys.exit(
                f"do play: {name} costs {cost} MC; the specified resources leave "
                f"{payment['megacredits']} MC to pay, but only {available_mc} MC are "
                "available. Add explicit eligible resource overrides (steel=N, ti=N, "
                "heat=N, or plants=N as applicable).")
        return payment

    if verb == "start":
        if wf.get("type") != "initialCards":
            sys.exit(f"not an initial-card prompt: {title_of(wf)}")
        responses = initial_card_responses(wf, rest)
        submit({"type": "initialCards", "responses": responses})
    elif verb == "prelude":
        if not is_prelude_play(wf):
            sys.exit(f"not a prelude-play prompt: {title_of(wf)}")
        names = validated_card_names(wf, rest, "prelude")
        submit({"type": "card", "cards": names})
    elif verb == "buy":  # research phase card purchase (top-level card select)
        if p.get("phase") != "research" or not is_research_purchase(wf):
            sys.exit(f"not a research-purchase prompt: {title_of(wf)}")
        names = validated_card_names(wf, rest, "buy")
        submit({"type": "card", "cards": names})
    elif verb == "draft":
        if (p.get("phase") != "drafting" or wf.get("type") != "card" or
                bool(wf.get("optional"))):
            sys.exit(f"not a mandatory standard-draft prompt: {title_of(wf)}")
        names = validated_card_names(wf, rest, "draft")
        submit({"type": "card", "cards": names})
    elif verb == "place":  # top-level space prompt (tile placement)
        if wf.get("type") != "space":
            sys.exit(f"not a space prompt: {title_of(wf)}")
        submit({"type": "space", "spaceId": rest[0]})
    elif verb == "pass":
        index, _ = find_option(wf, "pass")
        submit(or_response([index], {"type": "option"}))
    elif verb == "end":
        index, _ = find_option(wf, "end turn")
        submit(or_response([index], {"type": "option"}))
    elif verb == "heat":
        index, _ = find_option(wf, "heat into temperature")
        submit(or_response([index], {"type": "option"}))
    elif verb == "greenery":  # convert plants; rest[0] = spaceId
        index, _ = find_option(wf, "plants into greenery")
        submit(or_response([index], {"type": "space", "spaceId": rest[0]}))
    elif verb == "play":  # play project card: do play <name> [ti=N steel=N heat=N mc=N]
        if wf.get("type") == "projectCard":
            option, path = wf, []
        else:
            index, option = find_option(wf, "play project card")
            path = [index]
        overrides = [arg for arg in rest if "=" in arg]
        name_query = " ".join(arg for arg in rest if "=" not in arg).strip()
        if not name_query:
            sys.exit("do play: missing card name (run: tfm.py help do)")
        name = match_card(option["cards"], name_query)
        card = next(card for card in option["cards"] if card["name"] == name)
        cost = card.get("calculatedCost", 0)
        submit(or_response(path,
                           {"type": "projectCard", "card": name,
                            "payment": pay(cost, overrides, card)}))
    elif verb == "pay":
        if wf.get("type") != "payment":
            sys.exit(f"not a payment prompt: {title_of(wf)}")
        submit({"type": "payment", "payment": parse_payment(rest, wf)})
    elif verb == "sp":  # standard project: do sp asteroid|aquifer|greenery|city|power
        index, option = find_option(wf, "standard projects")
        name = match_card(option["cards"], " ".join(rest))
        cost = next(card.get("calculatedCost", 0) for card in option["cards"]
                    if card["name"] == name)
        submit(or_response([index],
                           {"type": "projectCard", "card": name,
                            "payment": {"megacredits": cost}}))
    elif verb == "action":  # blue card action: do action <card name>
        index, option = find_option(wf, "action from a played card")
        name = match_card(option["cards"], " ".join(rest))
        submit(or_response([index], {"type": "card", "cards": [name]}))
    elif verb == "sell":  # do sell <name> [<name>...]  (each arg one card; commas also split)
        index, option = find_option(wf, "sell patents")
        names = [match_card(option["cards"], name)
                 for arg in rest for name in arg.split(",")]
        submit(or_response([index], {"type": "card", "cards": names}))
    elif verb == "milestone":
        submit(nested_named_response(wf, ("claim", "milestone"),
                                     " ".join(rest), "milestone"))
    elif verb == "award":
        submit(nested_named_response(wf, ("fund", "award"),
                                     " ".join(rest), "award"))
    elif verb == "choose":  # fallback: do choose <index> ['<response json>']
        if len(rest) > 2:
            sys.exit("do choose: expected INDEX and optional JSON response")
        try:
            index = int(rest[0])
        except ValueError:
            sys.exit("do choose: INDEX must be an integer")
        if len(rest) > 1:
            response = json.loads(rest[1])
            submit(direct_choose_response(wf, index, response))
        else:
            submit(choose_response(wf, index, {"type": "option"}))


def cmd_opts():
    p = get_player()
    wf = p.get("waitingFor")
    if not wf:
        print(no_input_message(p))
        return
    print("\n".join(opt_lines(wf, p)))
    if wf.get("cards"):
        print("\n".join(card_text_lines(c["name"] for c in wf["cards"])))


def cmd_card(names):
    """Print full db records for each queried card (fuzzy: exact, unique
    substring, else list all substring hits)."""
    db = card_db()
    if not db:
        sys.exit("cards.json not found next to tfm.py — run extract_cards.py")
    for name in names:
        recs = card_info(name)
        if not recs:
            hits = sorted(k for k in db if any(w in k for w in name.lower().split()))
            recs = [r for k in hits for r in db[k]]
            if not recs:
                print(f"{name}: no match")
                continue
        for r in recs:
            req = (f" | req: {r['requirement']}"
                   if r.get("requirement") and not requirement_is_in_text(r) else "")
            vp = f" | VP: {r['vp']}" if r.get("vp") else ""
            tags = " ".join(r["tags"]) or "-"
            print(f"{r['name']}  ({r['cost']} MC, {r['type']}, {r['expansion']}, tags: {tags}{req}{vp})")
            print(f"  {r['text']}")


def cmd_brief():
    """One-call session snapshot with rules and conservative hand legality."""
    p = get_player()
    cmd_status(p)
    wf = p.get("waitingFor")
    print()
    cmd_hand(p, rules=True, legal_names=legal_project_cards(wf))
    print("\nWaiting for:" if wf else "\n" + no_input_message(p))
    if wf:
        for line in opt_lines(wf, p):
            print("  " + line)
        excluded_names = {
            card["name"] for key in ("cardsInHand", "preludeCardsInHand")
            for card in p.get(key, [])
        }
        if (p.get("phase") == "drafting" and wf.get("type") == "card" and
                wf.get("optional") is True):
            excluded_names.update(card["name"] for card in p.get("draftedCards") or [])
        choices = [card for card in wf.get("cards") or []
                   if card.get("name") not in excluded_names]
        for line in annotated_card_lines(choices):
            print("  " + line)


def neighbors(space, by_coord):
    """Upstream Board.computeAdjacentSpaces (middleRow=4)."""
    x, y = space["x"], space["y"]
    up, down = [(x, y - 1), (x + 1, y - 1)], [(x - 1, y + 1), (x, y + 1)]
    if y == 4:
        up, down = [(x, y - 1), (x + 1, y - 1)], [(x, y + 1), (x + 1, y + 1)]
    elif y > 4:
        up, down = [(x - 1, y - 1), (x, y - 1)], [(x, y + 1), (x + 1, y + 1)]
    coords = up + down + [(x - 1, y), (x + 1, y)]
    return [by_coord[c] for c in coords if c in by_coord]


def space_lines(p, ids):
    """Annotate space ids: placement bonus, ocean-adjacency MC, neighbor tiles."""
    board = [s for s in p.get("spaces", []) if s.get("y", -1) >= 0]
    by_coord = {(s["x"], s["y"]): s for s in board}
    by_id = {s["id"]: s for s in board}
    lines = []
    for sid in ids:
        s = by_id[sid]
        bonus = "".join(SPACE_BONUS.get(b, str(b)) for b in s.get("bonus", [])) or "-"
        adj = neighbors(s, by_coord)
        oceans = sum(1 for n in adj if n.get("tileType") == 1)
        tiles = [f"{TILE_TYPES.get(n['tileType'], n['tileType'])}({n.get('color') or 'neutral'})"
                 for n in adj if n.get("tileType") is not None and n.get("tileType") != 1]
        note = f" +{2 * oceans}MC(ocean adj)" if oceans else ""
        note += f" next to: {', '.join(tiles)}" if tiles else ""
        lines.append(f"  {sid}: bonus={bonus}{note}")
    return lines


def cmd_spaces():
    """Annotate the pending space choice: bonus, ocean-adjacency MC, neighbors."""
    p = get_player()
    wf = p.get("waitingFor") or {}
    ids = wf.get("spaces") or next(
        (o["spaces"] for o in wf.get("options") or [] if o.get("spaces")), None)
    if not ids:
        print("No space choice pending.")
        return
    print(f"{title_of(wf)}:")
    print("\n".join(space_lines(p, ids)))


def bar(cur, lo, hi, width=20):
    frac = (cur - lo) / (hi - lo) if hi > lo else 0
    filled = round(max(0.0, min(1.0, frac)) * width)
    return "#" * filled + "." * (width - filled)




def cmd_status(p=None):
    p = p or get_player()
    solo = len(p.get("players", [])) == 1
    gen, last_gen = p["generation"], p.get("lastSoloGeneration", 14)
    corp = ", ".join(c["name"] for c in p.get("corporationCards", []))

    identity = p.get("name", "?")
    print(f"=== {identity} — {corp or '?'} ({p.get('color', '?')}) | Generation {gen}"
          + (f" of {last_gen} (SOLO)" if solo else "") + f" | Phase: {p.get('phase')} ===")

    temp, oxy, oceans = p["temperature"], p["oxygenLevel"], p["oceans"]
    t_left, o_left, w_left = max(0, (8 - temp) // 2), max(0, 14 - oxy), max(0, 9 - oceans)
    print(f"\nGlobal parameters (steps left: {t_left + o_left + w_left}):")
    print(f"  Temp   {temp:>4}C  [{bar(temp, -30, 8)}]  {t_left} steps to +8C")
    print(f"  Oxygen {oxy:>4}%  [{bar(oxy, 0, 14)}]  {o_left} steps to 14%")
    print(f"  Oceans {oceans:>4}   [{bar(oceans, 0, 9)}]  {w_left} to place")
    if solo:
        gens_left = last_gen - gen + 1
        print(f"  -> {gens_left} generation(s) left (incl. current) to finish all parameters")
    if not solo:
        print("\nPlayers (* = selected, ACTIVE = current turn, ACTIONABLE = local input):")
        local_actionable = has_actionable_input(p)
        for player in p.get("players", []):
            marker = "*" if player.get("color") == p.get("color") else " "
            flags = []
            if player.get("isActive"):
                flags.append("ACTIVE")
            if marker == "*" and local_actionable:
                flags.append("ACTIONABLE")
            if player.get("color") in p.get("passedPlayers", []):
                flags.append("passed")
            state = f" [{' / '.join(flags)}]" if flags else ""
            vp_total = player.get("victoryPointsBreakdown", {}).get("total", "?")
            if vp_total in (0, "?") and (player.get("terraformRating") or 0) > 0:
                vp_total = "?"  # withheld by showOtherPlayersVP; never a real score
            print(f"  {marker} {player.get('name', '?')} ({player.get('color', '?')}): "
                  f"TR {player.get('terraformRating', '?')}, VP {vp_total}, "
                  f"MC {player.get('megacredits', '?')}, cards {player.get('cardsInHandNbr', '?')}"
                  f"{state}")

    vp = p["victoryPointsBreakdown"]
    parts = [f"TR {vp['terraformRating']}"]
    for key in ("greenery", "city", "milestones", "awards"):
        if vp.get(key):
            parts.append(f"{key} {vp[key]}")
    if vp.get("victoryPoints"):
        cards = ", ".join(f"{d['cardName']} {d['victoryPoint']:+}" for d in vp.get("detailsCards", []))
        parts.append(f"cards {vp['victoryPoints']}" + (f" ({cards})" if cards else ""))
    print(f"\nTR {p['terraformRating']} | VP total {vp['total']} = " + " + ".join(parts)
          + f" | Cards in hand: {p['cardsInHandNbr']} | Deck: {p['deckSize']}")

    print("\nResources (stock / production):")
    rows = [
        ("MC", p["megaCredits"], p["megaCreditProduction"]),
        ("Steel", p["steel"], p["steelProduction"]),
        ("Titanium", p["titanium"], p["titaniumProduction"]),
        ("Plants", p["plants"], p["plantProduction"]),
        ("Energy", p["energy"], p["energyProduction"]),
        ("Heat", p["heat"], p["heatProduction"]),
    ]
    for name, stock, prod in rows:
        print(f"  {name:<9} {stock:>3} / +{prod}")
    extra = []
    if p.get("steelValue", 2) != 2:
        extra.append(f"steel value {p['steelValue']}")
    if p.get("titaniumValue", 3) != 3:
        extra.append(f"titanium value {p['titaniumValue']}")
    if extra:
        print("  (" + ", ".join(extra) + ")")
    plants_needed = p.get("plantsNeededForGreenery")
    if not isinstance(plants_needed, (int, float)):
        plants_needed = (7 if any(c.get("name", "").casefold() == "ecoline"
                                  for c in p.get("corporationCards", [])) else 8)
    print(f"  Plants needed for greenery: {plants_needed}")

    tags = {t["tag"]: t["count"] for t in p.get("tags", []) if t.get("count")}
    if tags:
        print("\nTags: " + ", ".join(f"{k}:{v}" for k, v in sorted(tags.items(), key=lambda x: -x[1])))

    played = p.get("playedCards", [])
    print(f"\nPlayed cards ({len(played)}): " + ", ".join(c["name"] for c in played))
    active = active_card_lines(p)
    if active:
        print("Active (blue) cards:")
        print("\n".join(active))

    wf = p.get("waitingFor")
    if wf:
        label = "Optional input (non-actionable)" if is_optional_input(wf) else "Waiting for"
        print(f"\n{label}: {title_of(wf)}")


def prelude_hand_lines(p, rules=False):
    """Prelude cards still waiting to be played, with server warning details."""
    cards = p.get("preludeCardsInHand") or []
    if not cards:
        return []
    lines = [f"Preludes in hand ({len(cards)}):"]
    for card in sorted(cards, key=lambda item: item["name"]):
        flags = " [DISABLED]" if card.get("isDisabled") else ""
        if not rules:
            lines.append(f"  {card['name']}{flags}")
            continue
        notes = api_card_notes(card)
        notice = f" — {'; '.join(notes)}" if notes else ""
        lines.append(f"  {card['name']} — {card_rules(card)}{notice}")
    return lines


def cmd_hand(p=None, rules=False, legal_names=None):
    p = p or get_player()
    cards = p.get("cardsInHand", [])
    print(f"Hand ({len(cards)} cards; listed MC is current play cost), MC {p['megaCredits']}, "
          f"steel {p['steel']} (x{p['steelValue']}), titanium {p['titanium']} "
          f"(x{p['titaniumValue']}):")
    for c in sorted(cards, key=lambda c: c.get("calculatedCost", 0)):
        kind = f"  ({c['cardType']})" if c.get("cardType") else ""
        if not rules:
            flags = " [DISABLED]" if c.get("isDisabled") else ""
            print(f"  {c.get('calculatedCost', '?'):>3} MC  {c['name']}{kind}{flags}")
            continue
        reason = unavailable_card_reason(c, p, legal_names)
        if reason:
            notice = f" — NOT PLAYABLE: {reason}"
        else:
            notes = api_card_notes(c)
            notice = f" — {'; '.join(notes)}" if notes else ""
        print(f"  {c.get('calculatedCost', '?'):>3} MC  {c['name']}{kind} — "
              f"{card_rules(c)}{notice}")
    prelude_lines = prelude_hand_lines(p, rules)
    if prelude_lines:
        print("\n" + "\n".join(prelude_lines))

    drafted = p.get("draftedCards") or []
    if drafted:
        print(f"\nDrafted cards ({len(drafted)}; listed MC is current play cost):")
        for c in sorted(drafted, key=lambda c: c.get("calculatedCost", 0)):
            kind = f"  ({c['cardType']})" if c.get("cardType") else ""
            flags = " [DISABLED]" if c.get("isDisabled") else ""
            if not rules:
                print(f"  {c.get('calculatedCost', '?'):>3} MC  {c['name']}{kind}{flags}")
                continue
            notes = api_card_notes(c)
            notice = f" — {'; '.join(notes)}" if notes else ""
            print(f"  {c.get('calculatedCost', '?'):>3} MC  {c['name']}{kind} — "
                  f"{card_rules(c)}{notice}")


def render_card_choice(node, card, pad, startup_price=None):
    label = choice_cost(node, card, startup_price)
    separator = " — " if is_played_card_action(node) else " ("
    suffix = "" if is_played_card_action(node) else ")"
    detail = f"{separator}{label}{suffix}" if label else ""
    print(f"{pad}* {card['name']}{detail}")


def render_option(opt, p, indent=0, startup_price=None):
    pad = "  " * indent
    print(f"{pad}- {title_of(opt)}")
    summary = payment_summary(opt, p)
    if summary:
        print(f"{pad}    {summary}")
    for card in opt.get("cards", []):
        render_card_choice(opt, card, pad + "    ", startup_price)
    for sub in opt.get("options", []) or []:
        render_option(sub, p, indent + 1, startup_price)


def cmd_actions(raw=False):
    p = get_player()
    wf = p.get("waitingFor")
    if not wf:
        print(no_input_message(p))
        return
    if raw:
        print(json.dumps(wf, indent=1))
        return
    title = title_of(wf)
    hint = ""
    if wf.get("type") == "card":
        lo, hi = wf.get("min"), wf.get("max")
        if lo is not None and hi is not None:
            hint = f" (pick {lo}-{hi})"
    print(f"{title}{hint}:")
    summary = payment_summary(wf, p)
    if summary:
        print(f"  {summary}")
    startup_price = startup_purchase_price(wf, p)
    for card in wf.get("cards", []) or []:
        render_card_choice(wf, card, "    ", startup_price)
    for opt in wf.get("options", []) or []:
        render_option(opt, p, 1, startup_price)


def cmd_board():
    p = get_player()
    spaces = [s for s in p.get("spaces", []) if s.get("y", -1) >= 0]
    print("Board (per space: id, tile or placement bonus):")
    for y in sorted({s["y"] for s in spaces}):
        row = sorted((s for s in spaces if s["y"] == y), key=lambda s: s["x"])
        cells = []
        for s in row:
            tile = s.get("tileType")
            if tile is not None:
                label = TILE_TYPES.get(tile, f"tile{tile}")
                who = s.get("color") or ""
                cells.append(f"{s['id']}:{label}{'(' + who + ')' if who else ''}")
            else:
                bonus = "".join(SPACE_BONUS.get(b, str(b)) for b in s.get("bonus", []))
                cells.append(f"{s['id']}:{bonus or '--'}")
        print("  " * (abs(4 - y)) + " | ".join(cells))
    placed = [s for s in spaces if s.get("tileType") is not None]
    print(f"\n{len(placed)} tiles placed.")


def format_log_entry(entry):
    msg = entry.get("message", "")
    for i, d in enumerate(entry.get("data", [])):
        msg = msg.replace(f"${{{i}}}", str(d.get("value", "?")))
    return msg


def cmd_log(n=30):
    entries = fetch("/api/game/logs", id=current_player_id())
    for e in entries[-n:]:
        prefix = ">>> " if e.get("type") == 1 else "    "
        print(prefix + format_log_entry(e))


def state_line(p):
    return (f"gen {p['generation']} | TR {p['terraformRating']} | "
            f"temp {p['temperature']}C oxy {p['oxygenLevel']}% oceans {p['oceans']} | "
            f"MC {p['megaCredits']} steel {p['steel']} ti {p['titanium']} "
            f"plants {p['plants']} energy {p['energy']} heat {p['heat']}")


def is_optional_input(waiting_for):
    """Whether upstream says this input is informational and polling should continue."""
    return bool(waiting_for) and waiting_for.get("optional") is True


def has_actionable_input(p):
    """Whether the selected player's private view offers required input."""
    waiting_for = p.get("waitingFor")
    return bool(waiting_for) and not is_optional_input(waiting_for)


def cmd_watch(once=False, interval=10, timeout=1800, on=None):
    """Watch game progress until the requested trigger.

    Current upstream is cheapest through /api/waitingfor. Actionable mode
    polls with the selected player id; GO or REFRESH causes a private-view
    refresh, and only non-optional waitingFor state decides actionability.
    Optional input remains visible but keeps the watcher armed. Other modes use
    the spectator id so any game progress refreshes. Older forks fall back to
    comparing game-log lengths.

    Multiplayer defaults to actionable mode. It exits as soon as the selected
    player's refreshed private view has required input, or when the game ends.
    Solo retains the previous change default.
    """
    pid = current_player_id()
    deadline = time.monotonic() + timeout

    def request_budget():
        return max(0.001, min(30, deadline - time.monotonic()))

    try:
        p = get_player(request_timeout=request_budget())
    except TransportError as error:
        print(f"watch could not load the selected player: {error}")
        sys.exit(2)
    multiplayer = len(p.get("players", [])) > 1
    on = on or ("actionable" if multiplayer else "change")
    if on not in ("change", "generation", "actionable"):
        sys.exit("--on must be change, generation, or actionable")

    def exit_timeout():
        if on == "actionable":
            print("watch timed out before the selected player became actionable")
        else:
            print("watch timed out with no matching change")
        sys.exit(2)

    age, undo = p.get("gameAge", 0), p.get("undoCount", 0)
    gen = p["generation"]
    spectator = p.get("spectatorId")

    if on == "actionable" and (has_actionable_input(p) or p.get("phase") == "end"):
        print("Already actionable:" if has_actionable_input(p) else "Game already over:")
        print("  " + state_line(p), flush=True)
        return

    mode = "logs"
    poll_id = pid if on == "actionable" else spectator
    if poll_id:
        try:
            fetch("/api/waitingfor", request_timeout=request_budget(),
                  id=poll_id, gameAge=age, undoCount=undo)
            mode = "waitingfor"
        except Exception:
            if time.monotonic() >= deadline:
                exit_timeout()

    try:
        seen = len(fetch("/api/game/logs", request_timeout=request_budget(),
                         id=pid, generation=gen))
    except TransportError as error:
        print(f"watch could not load initial logs: {error}")
        sys.exit(2)
    print(f"Watching via {mode} for {on} (gen {gen}, gameAge {age}, "
          f"poll every {interval}s, timeout {timeout}s)")
    print("  " + state_line(p), flush=True)
    if is_optional_input(p.get("waitingFor")):
        print(f"Optional input (non-actionable): {title_of(p['waitingFor'])}", flush=True)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(interval, remaining))
        try:
            if mode == "waitingfor":
                result = fetch("/api/waitingfor", request_timeout=request_budget(),
                               id=poll_id, gameAge=age, undoCount=undo)
                if result.get("result") == "WAIT":
                    continue
            else:
                if len(fetch("/api/game/logs", request_timeout=request_budget(),
                             id=pid, generation=gen)) == seen:
                    continue
        except Exception as error:
            print(f"  [warn] poll failed: {error}", flush=True)
            continue
        try:
            p = get_player(request_timeout=request_budget())
            age, undo = p.get("gameAge", age), p.get("undoCount", undo)
            new = fetch("/api/game/logs", request_timeout=request_budget(),
                        id=pid, generation=gen)[seen:]
            rolled = p["generation"] != gen
            if rolled:
                gen = p["generation"]
                fresh = fetch("/api/game/logs", request_timeout=request_budget(),
                              id=pid, generation=gen)
                new, seen = new + fresh, len(fresh)
            else:
                seen += len(new)
        except Exception as error:
            print(f"  [warn] refresh fetch failed: {error}", flush=True)
            continue
        game_over = p.get("phase") == "end"
        actionable = has_actionable_input(p)
        print(f"--- change detected ({time.strftime('%H:%M:%S')}) ---")
        for entry in new:
            prefix = ">>> " if entry.get("type") == 1 else "    "
            print(prefix + format_log_entry(entry))
        print("  " + state_line(p), flush=True)
        if rolled:
            print(f"=== generation {gen} started ===", flush=True)
        if is_optional_input(p.get("waitingFor")):
            print(f"Optional input (non-actionable): {title_of(p['waitingFor'])}", flush=True)
        if actionable:
            print(f"=== ACTIONABLE: {title_of(p['waitingFor'])} ===", flush=True)
        if game_over:
            print("=== GAME OVER ===", flush=True)
        if on == "actionable" and (actionable or game_over):
            return
        if once and (on == "change" or rolled or game_over):
            return
    if on == "actionable" or once:
        exit_timeout()


def cmd_json(out=None):
    p = get_player()
    text = json.dumps(p, indent=2)
    if out:
        Path(out).write_text(text)
        print(f"Wrote {len(text)} bytes to {out}")
    else:
        print(text)


def usage_error(command, message):
    route = f"tfm.py help {command}" if command else "tfm.py help"
    raise SystemExit(f"{message}\nRun: {route}")


def cmd_help(command=None):
    """Print the one-screen command index or one command's manual."""
    if command is None:
        print(TOP_HELP)
        return
    manual = COMMAND_HELP.get(command)
    if manual is None:
        raise SystemExit(f"Unknown command: {command}\n\n{TOP_HELP}")
    print(manual)


def main():
    global _PLAYER_ID
    _PLAYER_ID = None
    args = sys.argv[1:]
    if "--player-id" in args:
        index = args.index("--player-id")
        if index + 1 >= len(args):
            usage_error(None, "--player-id requires a player credential")
        player_id = args[index + 1]
        if not player_id.startswith("p") or len(player_id) == 1:
            usage_error(None, "--player-id must begin with 'p'")
        _PLAYER_ID = player_id
        del args[index:index + 2]

    help_flags = ("--help", "-h")
    if args and args[0] in ("help", *help_flags):
        if args[0] in help_flags:
            if len(args) > 1:
                usage_error(None, f"{args[0]} does not take a command; use `help <command>`")
            command = None
        else:
            if len(args) > 2:
                usage_error(None, "help accepts at most one command")
            command = args[1] if len(args) == 2 and args[1] not in help_flags else None
        cmd_help(command)
        return

    cmd = args[0] if args else "status"
    if any(flag in args[1:] for flag in help_flags):
        cmd_help(cmd)
        return
    if cmd in COMMAND_HELP and cmd not in ("create", "card") and not _PLAYER_ID:
        usage_error(cmd, "Missing --player-id p...")

    if cmd == "create":
        cmd_create(args[1:])
    elif cmd == "status":
        cmd_status()
    elif cmd == "hand":
        cmd_hand(rules=True)
    elif cmd == "actions":
        if any(arg != "--raw" for arg in args[1:]):
            usage_error("actions", "actions accepts only --raw")
        cmd_actions(raw="--raw" in args)
    elif cmd == "board":
        cmd_board()
    elif cmd == "log":
        if len(args) > 2:
            usage_error("log", "log accepts at most one entry count")
        try:
            count = int(args[1]) if len(args) == 2 else 30
        except ValueError:
            usage_error("log", "log entry count must be an integer")
        cmd_log(count)
    elif cmd == "json":
        if len(args) == 1:
            out = None
        elif len(args) == 3 and args[1] == "--out":
            out = args[2]
        else:
            usage_error("json", "json accepts only --out FILE")
        cmd_json(out)
    elif cmd == "submit":
        if len(args) != 2:
            usage_error("submit", "submit requires one JSON response or - for stdin")
        cmd_submit(args[1])
    elif cmd == "do":
        if len(args) < 2:
            usage_error("do", "do requires a move verb")
        cmd_do(args[1:])
    elif cmd == "opts":
        cmd_opts()
    elif cmd == "card":
        if len(args) < 2:
            usage_error("card", "card requires at least one name")
        cmd_card(args[1:])
    elif cmd == "brief":
        cmd_brief()
    elif cmd == "spaces":
        cmd_spaces()
    elif cmd == "watch":
        once = False
        interval = 10
        timeout = 1800
        on = None
        index = 1
        while index < len(args):
            option = args[index]
            if option == "--once":
                once = True
                index += 1
                continue
            if option not in ("--interval", "--timeout", "--on"):
                usage_error("watch", f"Unknown watch option: {option}")
            if index + 1 >= len(args):
                usage_error("watch", f"{option} requires a value")
            value = args[index + 1]
            if option == "--on":
                on = value
            else:
                try:
                    seconds = int(value)
                except ValueError:
                    usage_error("watch", f"{option} must be an integer")
                if option == "--interval":
                    interval = seconds
                else:
                    timeout = seconds
            index += 2
        cmd_watch(once=once, interval=interval, timeout=timeout, on=on)
    else:
        raise SystemExit(f"Unknown command: {cmd}\n\n{TOP_HELP}")


if __name__ == "__main__":
    try:
        main()
    except TransportError as error:
        print(f"Network error: {error}", file=sys.stderr)
        sys.exit(2)
