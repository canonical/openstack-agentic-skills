# Troubleshooting

## `charmcraft` fails before it even prompts for login

```
Unable to create/access cache directory: None
...
PermissionError: /home/<user>, writable by another user
```

`charmcraft` (via `platformdirs`) refuses to create its cache directory
under a world-writable `$HOME`. Check and fix:

```bash
stat -c '%a %U:%G %n' "$HOME"
chmod o-w "$HOME"
```

## `charmcraft whoami` / `charmcraft login` fails with "Invalid macaroon" or wrong password

The account may use Canonical/Google SSO on `charmhub.io` with no separate
Ubuntu One password set. Fix by resetting the password at
<https://login.ubuntu.com/+login> ("Forgot password?"), then retry
`charmcraft login` with the new password (and a 2FA code if prompted).

`charmcraft login` always prompts for email/password directly — it does not
open a browser-based SSO flow, even with `--export=<file>`.

## `charmcraft status <charm> --format json` fails with a permission error

```
Store operation failed:
- permission-required: No publisher or collaborator permission for the <charm> charm package
```

The logged-in account isn't a publisher/collaborator on that specific charm.
Ask an existing collaborator to add the account via
`https://charmhub.io/<charm>/collaboration`, or
`charmcraft promote-collaborator <charm> --invite <username>`.

## `snapcraft promote <snap> ...` fails with "not found or not owned by this account"

Same shape of problem, but for the Snap Store. Check what the account can
already see:

```bash
snapcraft names
```

If the snap is missing from the list, ask the current owner to invite the
account as a collaborator:

```bash
snapcraft create-collaboration-invite <snap>
```

or via `https://snapcraft.io/<snap>/collaboration`. The account accepts the
invite, then `snapcraft names` should list the snap.

## `snapcraft login` / `charmcraft login` prompts hang or error with "no tty"

Both commands need an interactive terminal (email, password, and usually a
2FA code). They cannot run through a background or non-interactive shell.
Ask the user to run them directly in their own terminal, then confirm back
before continuing.
