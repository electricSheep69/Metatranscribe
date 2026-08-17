# Running the watcher automatically

`watch.sh` runs in the foreground and stops when you close the terminal. To keep
it running permanently, load it as a launchd agent.

## Install

1. Copy the plist template and substitute your paths:

```bash
sed "s|__HOME__|$HOME|g; s|__REPO__|$(pwd)|g" \
  launchd/com.local.meetmom.watch.plist \
  > ~/Library/LaunchAgents/com.local.meetmom.watch.plist
```

2. Load it:

```bash
launchctl load ~/Library/LaunchAgents/com.local.meetmom.watch.plist
```

The watcher now starts at login and restarts if it crashes.

## Check it is running

```bash
launchctl list | grep meetmom
```

Logs are written to `~/Library/Logs/meetmom-watch.log` and
`~/Library/Logs/meetmom-watch.err`.

## Stop it

```bash
launchctl unload ~/Library/LaunchAgents/com.local.meetmom.watch.plist
```

## Permissions

The first time the agent touches your recording or Documents folders, macOS may
block it silently. Grant **Full Disk Access** to `/bin/zsh` in
**System Settings → Privacy & Security → Full Disk Access**, or move the watched
folder somewhere outside the protected directories (anywhere under `~/Movies`
generally works without extra permissions).

## Is this worth it?

Only if you record frequently. Running `./scripts/watch.sh` in a terminal tab
before a meeting is simpler, easier to reason about, and easier to stop. The
launchd agent is for the case where you want to never think about it again.
