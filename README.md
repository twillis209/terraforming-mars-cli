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
agent. For example:

> Here is my Terraforming Mars player link:
> `https://terraforming-mars.herokuapp.com/player?id=p...`. Play the game
> autonomously.

The agent will save the link locally and use it for future requests. You can
then ask:

- “Check my game and recommend the best next move. Do not submit anything.”
- “Plan the rest of this generation for me.”
- “Review my recent moves and explain what I could improve.”
- “Find the best greenery placement.”
- “Play the best legal move and explain your choice.”
- “Watch the game and tell me when the state changes.”

The agent can inspect game state, cards, legal actions, the board, and recent
logs. It can also submit moves. Be explicit about whether you want advice only
or permission for the agent to play.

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
