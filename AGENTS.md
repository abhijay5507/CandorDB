# Repository instructions

## Hard rules

- Do not add comments to source code. Keep code self-explanatory through clear names and small functions. This applies to inline comments, block comments, and docstrings.
- Do not create, edit, or otherwise write to `README.md` during development. Update it only in the final documentation phase, when explicitly working on project documentation.

## Implementation guidelines

- Keep the project suitable for one person to understand and maintain: prefer straightforward code and the standard library where practical.
- Work in small phases. Keep each phase focused, runnable, and consistent with the current project scope.
- Treat generated SQL and user input as untrusted. Enforce read-only access and resource limits in the database execution layer; prompts alone are not a safety control.
- Keep secrets and machine-specific settings out of source control. Read configuration from environment variables.
- Avoid adding dependencies, abstractions, services, or features until the current phase needs them.
- When changing behavior, update or add focused automated checks where appropriate. Do not claim checks passed unless they were run.
