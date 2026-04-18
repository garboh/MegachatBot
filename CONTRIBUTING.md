# Contributing to MegaChat

Thank you for your interest in contributing!

## Getting Started

1. Fork the repository and clone your fork.
2. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv venv && source venv/bin/activate
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in a test bot token and a local database.
4. Run `database.sql` to initialise the schema.

## Workflow

- **One feature or fix per pull request.** Keep PRs focused.
- Branch off `main` using a descriptive name: `feature/interest-tags`, `fix/matchmaking-race`.
- Write clear commit messages in the imperative mood: *"Add leaderboard command"*, *"Fix XP deduction before Spotlight post"*.

## Code Style

- Follow [PEP 8](https://peps.python.org/pep-0008/).
- Use `async`/`await` consistently — no blocking calls inside handlers.
- Add new translation strings to **both** `"it"` and `"en"` keys in `texts.py`.
- Escape all user-submitted text with `html.escape()` before embedding it in HTML messages.
- Never hardcode credentials, channel IDs, or tokens — use `config.py` / environment variables.

## Adding a New Command

1. Write the handler function in `main.py`.
2. Add translations (IT + EN) to `texts.py`.
3. Register the handler with `app.add_handler(CommandHandler(...))` in the `__main__` block.
4. Document it in the **Commands Reference** table in `README.md`.

## Reporting Bugs

Open an issue with:
- Python version and OS
- Full traceback from the logs (`sudo journalctl -u megachat -n 100`)
- Steps to reproduce

## Security Issues

Please **do not** open a public issue for security vulnerabilities. Contact the maintainer directly.
