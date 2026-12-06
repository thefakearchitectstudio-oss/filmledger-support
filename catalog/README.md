# FilmLedger open film catalog

`recent-v1.json` contains only structured film labels, release years and public film identifiers from Wikidata. Wikidata structured data is CC0. No account, diary, or device data is included.

The scheduled action checks the nearby release window and recently changed Wikidata film entries. It prioritizes releases in the current window and retains up to 10,000 recent verified additions and corrections. Conflicting identifiers are skipped. The film index built into the app remains available independently of this rolling supplement. A failing source request leaves the last published version in place.

`deltas-v2.json` lists immutable SHA-256 addressed JSON chunks ordered by revision.
The initial revision seeds compatible clients. Subsequent revisions contain only added
or changed records. Clients verify and persist each downloaded chunk before applying
the new revision in SQLite, and retry from the first missing chunk. A successful
manifest check without a new revision downloads no film records. The v1 feed remains
available for earlier app releases.
