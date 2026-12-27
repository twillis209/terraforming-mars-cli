# Terraforming Mars CLI

Use an AI coding agent to inspect, explain, and play your live game on the
open-source [Terraforming Mars](https://github.com/terraforming-mars/terraforming-mars)
app. The agent runs the CLI; you talk to the agent in plain language.

It works with Claude Code and other agent harnesses that can run terminal
commands.

https://github.com/user-attachments/assets/c62c0c10-b984-4879-9d94-73f837372824

## Setup

Clone the repository, enter the directory, and launch your agent. For Claude
Code:

```sh
git clone https://github.com/deltazefiro/terraforming-mars-cli.git
cd terraforming-mars-cli
claude
```

For another agent harness, launch it with `terraforming-mars-cli` as its working
directory.

## Usage

To begin a new game, tell the agent what you want. For example:

> Create a 2-player game. You play as the second player, and give me the first
> player's link. Good luck!

Already in a game? Paste your **player link** into the agent and say what you
want it to do. For example:

> Here is my Terraforming Mars player link:
> `https://terraforming-mars.herokuapp.com/player?id=p...`. Check the game and
> recommend my best move, but do not submit anything.

Other things you can ask:

- “Plan the rest of this generation for me.”
- “Review my recent moves and explain what I could improve.”
- “Find the best greenery placement.”
- “Play the best legal move and explain your choice.”
- “Watch the game and tell me when I need to act.”

The agent can inspect game state, cards, legal actions, the board, opponents,
and recent logs. Be explicit about whether you want advice only or permission
to submit moves.

### Play against a bot

Play a 2-player game (Tharsis map; base game, or with Corporate Era, Prelude and
Colonies all together) against a bot that runs
entirely on your computer, with no account, API key or cost. It works on macOS
and Linux. You need [git](https://git-scm.com),
[Node.js 26 or newer](https://nodejs.org) and
[Python 3.10 or newer](https://www.python.org/downloads/).

Set up once. This downloads and builds the game server, which takes a few
minutes and about 400 MB of disk space:

```sh
git clone https://github.com/twillis209/terraforming-mars-cli.git
cd terraforming-mars-cli
scripts/setup-bot
```

Then, whenever you want a game:

```sh
scripts/play-bot            # you go first
scripts/play-bot --second   # the bot goes first
scripts/play-bot --expansions   # with Corporate Era, Prelude and Colonies
scripts/play-bot --classic      # on the game's own page instead of the one-screen one
```

Your seat opens in the browser on a page that fits one laptop screen: the board, both
players, your actions, the log and your cards, with nothing to scroll past. Point at a small card
or colony to enlarge it, and use the tabs for played cards and colonies. The game's own page
works for the same game too; `play-bot` prints both links.

The servers start by themselves if they are not already running. To make the bot easier, add `--player learned+buyall` (medium),
`--player learned` (easy) or `--player rule` (beginner).

**Playing offline, such as on a flight.** Once set up, the game needs no internet
connection. Before you leave, turn Wi-Fi off and play a turn or two to check.

- Closing the laptop lid only pauses the game. Keep the tab open, or save the
  `Your link` address that `play-bot` prints so you can get back in.
- After restarting the computer, run `scripts/play-bot` to bring the server back,
  then open your saved link and restart that game's bot as below.
- The game server keeps running in the background. To stop it when you have finished
  playing: `pkill -f build/src/server/server.js; pkill -f ui/serve.mjs`.
- If the bot stops responding, restart it. `BOT_ID` is the `p...` part of the log
  filename that `play-bot` prints, not the ID in your own link:

  ```sh
  .venv/bin/python tfmbot.py --player-id BOT_ID --chooser sim --sim-player plan:16:2+buyall
  ```

**Sharing a game.** Games against people are the best guide to what the bot still gets
wrong. After a game, run `scripts/share-game`, or ask your coding agent to share it.
It posts the result, your comments and the full record of moves as a **public** issue
on this repository, under your GitHub name, after showing you what it will post and
asking. You need the [GitHub CLI](https://cli.github.com), signed in once with
`gh auth login`. Without it, the script writes a file you can send instead.

**Playing against Claude instead.** Create a game and hand one seat to the
headless bot, which asks Claude for its decisions and costs API credits:

```sh
python3 tfm.py create --players 2           # prints a link for each seat
.venv/bin/python tfmbot.py --player-id p... # the bot's seat (needs ANTHROPIC_API_KEY)
```

Open the other seat's link in your browser. The bot prints a line per decision
with a short reason, and stops at game end or at `--max-cost` dollars.

To compare two bot versions, `tournament.py` plays them against each other
over mirrored deals and reports which is stronger (see `CLAUDE.md`).

## Disclaimer

This is an unofficial community tool. It is not affiliated with or endorsed by
FryxGames, Stronghold Games, Asmodee Digital, Steam, or the maintainers of the
open-source Terraforming Mars app. Terraforming Mars names and trademarks
belong to their respective owners.

The CLI connects to third-party game servers and can submit irreversible moves.
Use it at your own risk and follow the rules of the server you connect to.

## Credits

- **Jacob Fryxelius and FryxGames** for creating and publishing Terraforming
  Mars, the game this project builds on.
- The contributors to the
  [open-source Terraforming Mars web game](https://github.com/terraforming-mars/terraforming-mars)
  for the game implementation, server, and API that make this CLI possible.
- **Simeon Simeonov** for the
  [Terraforming Mars card reference](https://github.com/ssimeonoff/ssimeonoff.github.io)
  used for the CLI's bundled card rules.
