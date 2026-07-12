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

Paste your game's **player link** (the URL containing `?id=p...`) into the
agent. For a multiplayer game, paste the **game/homepage link** containing
`?id=g...`; the CLI discovers and saves every player. You may also provide
multiple player links explicitly. For example:

> Here is my Terraforming Mars game link:
> `https://terraforming-mars.herokuapp.com/game?id=g...`. Play both players
> autonomously.

The agent will save the links locally and use them for future requests. The
multiplayer commands are also available directly:

```sh
python3 tfm.py set-id 'https://terraforming-mars.herokuapp.com/game?id=g...'
python3 tfm.py players                 # names, colors, and pending input
python3 tfm.py --player red brief      # target one command by index/name/color/id
python3 tfm.py use 2                   # persist the selected player
python3 tfm.py watch                    # watch the stored selection until it must act
python3 tfm.py watch --once --on change # explicitly exit on the next game change
```

You can then ask:

- “Check my game and recommend the best next move. Do not submit anything.”
- “Plan the rest of this generation for me.”
- “Review my recent moves and explain what I could improve.”
- “Find the best greenery placement.”
- “Play the best legal move and explain your choice.”
- “Watch the game and tell me when the state changes.”

The agent can inspect game state, cards, legal actions, the board, opponents,
and recent logs. It can target any configured player and submit moves for that
player. Be explicit about whether you want advice only or permission for the
agent to play.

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
