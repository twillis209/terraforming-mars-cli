# Terraforming Mars CLI

Play Terraforming Mars in your browser against a bot that runs on your own computer:
[how to play](#play-against-the-bot). It plays 2-player games on the Tharsis map: either the base game
(no expansions, no Corporate Era), or Corporate Era, Prelude and Colonies all together,
with or without drafting.

You can also use the repo as it was first intended, with
[an AI coding agent](#use-an-ai-agent) that advises you or plays for you.

## Background

This is a fork of deltazefiro's
[Terraforming Mars CLI](https://github.com/deltazefiro/terraforming-mars-cli). Whilst it
began as a project to enable LLMs to play Terraforming Mars (TM), I've since found an
old-fashioned bot works much better (for the time being at least). My purpose in doing
this work was to give my partner (love you, dear!) a better bot than the one available in Asmodee's TM game.

Just about the time I managed to have it beat her 2-1, though, I found out that there's
been another, more comprehensive effort to provide a decent bot at
[tfmbot.com](https://tfmbot.com/)! This one absolutely demolishes me and is much stronger
than the bot in this repo.

## Play against the bot

The bot runs entirely on your computer. It works on
macOS and Linux. You need [git](https://git-scm.com),
[Node.js 26 or newer](https://nodejs.org) and
[Python 3.10 or newer](https://www.python.org/downloads/).

Set up once. This downloads and builds the game server, which takes a few minutes and
about 400 MB of disk space:

```sh
git clone https://github.com/twillis209/terraforming-mars-cli.git
cd terraforming-mars-cli
scripts/setup-bot
```

Then, whenever you want a game:

```sh
scripts/play-bot                # base game, you go first
scripts/play-bot --expansions   # with Corporate Era, Prelude and Colonies
```

Your seat opens in the browser on a page that fits one laptop screen. Point at a small
card or colony to enlarge it, and use the tabs for played cards and colonies.

Options, which you can combine:

| Option | Effect |
|---|---|
| `--draft` | With `--expansions`: draft the four cards of each generation after the first |
| `--second` | The bot goes first |
| `--classic` | Use the game's own page instead of the one-screen one |
| `--player PLAYER` | Play an easier bot: see [Difficulty](#difficulty) |

### Difficulty

There are four levels, and each works with every kind of game:

| Level | Option | How it plays |
|---|---|---|
| Hard | none (the default) | Before each action, simulates games to check whether another move beats its first choice. Chooses its cards the same way |
| Medium | `--player learned+buyall` | Simulates games to choose cards, but plays its first choice of action |
| Easy | `--player learned` | Always plays its first choice, learned from games against itself. Buys and drafts cards without simulating |
| Beginner | `--player rule` | Follows a few fixed rules |

In matches between the bots, each level won at least 80% of its games against the one below.

How hard the default bot is also depends on the kind of game. Bots can't measure this, because
in every match both sides play the same kind of game. The only guide is games against people,
and there are few of those:

| Game | Default bot against people |
|---|---|
| Base game | The most tested. Won 4 of 5 since it was last retrained |
| `--expansions` | Won the only game recorded so far |
| `--expansions --draft` | Drew its only game 100–100, losing the tie-break on leftover M€ |

### Play offline

Once set up, the game needs no internet connection. Before a flight, turn Wi-Fi off and
play a turn or two to check. Closing the laptop lid only pauses the game. Keep the tab
open, or save the `Your link` address that `play-bot` prints so you can get back in.

### If something stops

- **The bot stops responding:** restart it with the command below. `BOT_ID` is the `p...`
  part of the log filename that `play-bot` prints (`logs/play-bot-BOT_ID.out`), not the ID
  in your own link. `PLAYER` is the bot name on the `Bot:` line it prints:
  `plan:16:2+buyall` for the base game and `plan:32~4:2+buyall:160~4` with `--expansions`,
  unless you chose another.

  ```sh
  .venv/bin/python tfmbot.py --player-id BOT_ID --chooser sim --sim-player PLAYER
  ```

- **You restarted the computer:** run `scripts/play-bot --server-only` to bring the servers
  back, then open your saved link and restart that game's bot as above.
- **You have finished playing:** the servers keep running in the background. To stop them:
  `pkill -f build/src/server/server.js; pkill -f ui/serve.mjs`.

### Share a game

Games against people are the best guide to what the bot still gets
wrong. After a game, run `scripts/share-game`, or ask your coding agent to share it.
It posts the result, your comments and the full record of moves as a **public** issue
on this repository, under your GitHub name, after showing you what it will post and
asking. You need the [GitHub CLI](https://cli.github.com), signed in once with
`gh auth login`. Without it, the script writes a file you can send instead.

## Use an AI agent

Clone the repository as above (`scripts/setup-bot` isn't needed for games on the public
server), then launch Claude Code, or another agent that can run terminal commands, from
the `terraforming-mars-cli` directory. Tell it what you want in plain language.
To start a game, for example:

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

If you have run `scripts/setup-bot`, the tools use the server on your own computer. To use
the public one, launch the agent with
`TFM_BASE_URL=https://terraforming-mars.herokuapp.com` set, for example
`TFM_BASE_URL=https://terraforming-mars.herokuapp.com claude`.

### Play against Claude

You can hand a seat to Claude instead of the bot. This costs API credits and needs
`ANTHROPIC_API_KEY` set. Run `scripts/setup-bot` once, and `scripts/play-bot --server-only` if
the game server isn't running. Then:

```sh
python3 tfm.py create --players 2           # prints a link for each seat
.venv/bin/python tfmbot.py --player-id p... # the ID from Claude's link
```

Open the other seat's link in your browser. Claude's seat prints a line per decision with
a short reason, and stops at game end or at `--max-cost` dollars (10 by default).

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
- **deltazefiro** for the original
  [Terraforming Mars CLI](https://github.com/deltazefiro/terraforming-mars-cli).
- **Simeon Simeonov** for the
  [Terraforming Mars card reference](https://github.com/ssimeonoff/ssimeonoff.github.io)
  used for the CLI's bundled card rules.
