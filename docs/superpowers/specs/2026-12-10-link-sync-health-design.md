# Linked-name sync + link health: design (2026-12-10)

Short design, approved by the owner.

## Why
`/link` stores the Minecraft name at link time, so `members.json` and the website show a stale
name after a rename; and admins can't see which links are broken.

## What
- **Name sync:** every hourly members export first asks the stats API for each link's current
  name (`/player/<uuid>`) and saves it to `player_links.json` when it changed. API down → old
  names kept, the export still runs.
- **Link health:** the same pass builds a report shown in `/sync_status`:
  `🔗 links: N of M members linked, checked <time>` plus problems: a link whose uuid the API no
  longer finds (404), and a link held by someone without a member / trial / inactive role (left
  the server or lost the role). Users shown as `<@id>` (never pings).
- **Report only:** nothing is unlinked automatically (a member losing a role for a day keeps the
  link); an admin uses `/unlink @user`.

## Decisions
- One pass inside the existing hourly members export (no new loop; the export is what the site
  reads). Name updates re-check the uuid in the file before saving, so a `/link` that happened
  meanwhile is not overwritten.
- Logic in `Chronos-Library/playerLinkLibrary.py` (`refresh_links`, `format_link_report`),
  tested; `membersExport.py` and `syncCommand.py` only call it.
