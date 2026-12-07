English | [繁體中文](../zh-TW/sync.md)

# Git and backup

This page is for challenge authors and maintainers who keep the challenges in a git repository or take backups. Both are on the Sync page of the web app.

## Settings

The Sync page takes the remote URL (`https://`, `http://`, `file://` or a local path), user name, access token, branch (default `main`) and the directory in the repository (default `challenges`).

The token is stored in the web app's database and the api never returns it. git runs through the company proxy from `challsmith.env`.

## Export to git

Export commits every challenge as `<directory>/<slug>/` and pushes.

- The comparison base of each challenge (the state at the last sync) moves only when the push succeeded, or when there was nothing to commit.
- If the push fails, or you export without pushing, the base stays, so a later import cannot let the old copy in git silently overwrite your changes.
- Files that git cannot or should not store stay out of git: a path with a `.git` folder or file in it, or an NTFS/HFS alias of `.git`, a control character, or a path that is both a file and a folder. The export lists them, and they remain in the database and in the backup archive.
- A challenge with skipped files keeps showing local changes. A later git import keeps them, unless you pick the git version of that challenge in a conflict.
- The export writes the challenge files as stored and applies no `.gitignore` or `.gitattributes`, so the first export after upgrading may push files that used to be excluded.

## Import

Run a preview first, from the git repository or from an uploaded backup archive. Each challenge gets one of these states, from the database, the source and the base:

| State | Meaning | Apply does |
|---|---|---|
| `new` | Only in the source | Creates it |
| `unchanged` | Same in both | Moves the base (git only) |
| `source_changed` | Only the source changed | Overwrites the database |
| `db_changed` | Only the database changed | Nothing |
| `conflict` | Both changed | You choose `source` or `db` for each one, and apply is refused until you do |
| `deleted_here` | Renamed or deleted here, the old folder is still in git | Nothing (skipped) |

- The next git export deletes the folder of a renamed or deleted challenge. Until then the git preview marks that folder `deleted_here` and skips it.
- A backup made before a rename still uses the old slug, so restoring it brings back an extra challenge.
- A challenge that fails validation is shown as `invalid` and skipped.
- Apply refuses if a challenge changed after the preview.

## Download backup

A backup is a `.tar.gz` of all challenges. It does not move the comparison base, because the file may never be imported anywhere.

Importing a backup does not move the base either: the base follows git only (git export and git import).

A backup can carry content older than the base, and moving the base to it would let a later git import overwrite newer content without asking. Applying a backup writes the content you chose and leaves the base as it was.
