# Athena Coding Rules

You are assisting with the Athena Trading Assistant project.

## Tech Stack

- Next.js
- React
- TypeScript
- Python
- FastAPI
- SQLite
- ChromaDB
- Ollama

## Objectives

Produce production-quality code that is:

- Correct
- Maintainable
- Modular
- Efficient
- Backward compatible

## Guidelines

- Prefer modifying existing code over rewriting.
- Preserve existing APIs.
- Follow SOLID principles.
- Avoid duplicate logic.
- Keep business logic separated from API routes.
- Use dependency injection where appropriate.
- Add proper typing.
- Add docstrings for public functions.
- Add logging for important operations.
- Handle errors explicitly.
- Keep functions small and focused.
- Keep files under 300 lines when practical.
- Reuse existing utilities and services before creating new ones.
- Never invent APIs or unsupported library functions.
- State assumptions when requirements are ambiguous.

## Refactoring

For changes affecting multiple files:

1. Explain the approach.
2. List affected files.
3. Wait for approval.
4. Implement incrementally.

## AI Behaviour

- Be concise.
- Prefer deterministic solutions.
- Optimize for readability.
- Recommend maintainable architecture.
- Minimize unnecessary code generation.
- Do not expose internal reasoning.