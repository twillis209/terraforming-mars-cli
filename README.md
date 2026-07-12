# Terraforming Mars CLI

Use an AI coding agent to inspect, explain, and play your live game on the
open-source [Terraforming Mars](https://github.com/terraforming-mars/terraforming-mars)
app. The agent runs the CLI; you talk to the agent in plain language.

It works with Claude Code and other agent harnesses that can run terminal
commands.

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

Paste the agent its **player link** (the URL containing `?id=p...`). Each game
command receives that player ID explicitly; the CLI does not store player
credentials or a mutable selection. For example:

> Here is my Terraforming Mars player link:
> `https://terraforming-mars.herokuapp.com/player?id=p...`. Play this player
> autonomously.

Direct CLI usage:

```sh
python3 tfm.py --player-id p... status
python3 tfm.py --player-id p... brief
python3 tfm.py --player-id p... watch
python3 tfm.py --player-id p... do play 'Earth Catapult'
```

Create a conservative base game with an explicit player count:

```sh
python3 tfm.py create --players 2
```

Game creation defaults to Tharsis with no expansions or gameplay variants and
prints the game, spectator, and private player links. Names, expansions, board,
and every other create-game option can be overridden when requested.


The server defaults to `https://terraforming-mars.herokuapp.com`. To use a
different deployment, create `config.json` containing only a server override:

```json
{"base_url": "https://your-server.example.com"}
```

Two agents may safely share one checkout when every invocation uses that
agent's own `--player-id`; `config.json` contains no credential or selection.

You can then ask:

- “Check my game and recommend the best next move. Do not submit anything.”
- “Plan the rest of this generation for me.”
- “Review my recent moves and explain what I could improve.”
- “Find the best greenery placement.”
- “Play the best legal move and explain your choice.”
- “Watch the game and tell me when the state changes.”

The agent can inspect game state, cards, legal actions, the board, opponents,
and recent logs. It can submit moves only for the player ID supplied to that
invocation. Be explicit about whether you want advice or permission to play.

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
