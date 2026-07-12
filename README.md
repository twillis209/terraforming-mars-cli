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

For another agent harness, open `terraforming-mars-cli` as its working
directory.

Paste your game's **player link** (the URL containing `?id=p...`) into the
agent. For example:

> Here is my Terraforming Mars player link: `PLAYER_LINK`. Set it up, check my
> game, and recommend my next move. Do not submit anything.

The agent will save the link locally and use it for future requests.

## What to ask

- “Check my game and recommend the best next move. Do not submit anything.”
- “Plan the rest of this generation for me.”
- “Review my recent moves and explain what I could improve.”
- “Find the best greenery placement.”
- “Play the best legal move and explain your choice.”
- “Watch the game and tell me when the state changes.”

The agent can inspect game state, cards, legal actions, the board, and recent
logs. It can also submit moves. Be explicit about whether you want advice only
or permission for the agent to play.

## Start a new game

Each game has a new player link. Paste the new link into your agent and ask it
to switch to that game.

## Privacy

Anyone with the player link can read the game and submit moves. Do not share or
commit `config.json`.

## Quick check

If the agent cannot access your game, ask it to verify the saved player link
and diagnose the connection.

The CLI uses only the Python standard library and supports the current
Terraforming Mars server as well as older community forks.

## Disclaimer

This is an unofficial community tool. It is not affiliated with or endorsed by
FryxGames, Stronghold Games, Asmodee Digital, Steam, or the maintainers of the
open-source Terraforming Mars app. Terraforming Mars names and trademarks
belong to their respective owners.

The CLI connects to third-party game servers and can submit irreversible moves.
Use it at your own risk and follow the rules of the server you connect to.

## Credits

Terraforming Mars was designed by **Jacob Fryxelius** and published by
**FryxGames**. The original game's systems, strategy, and world are the
foundation for everything this tool supports.

Deep thanks to every contributor behind the
[open-source Terraforming Mars web game](https://github.com/terraforming-mars/terraforming-mars).
Their work implementing the game rules, cards, expansions, server, and API made
it possible for the community to play online—and made this CLI possible. This
project is only a small companion to their work and would not exist without it.
