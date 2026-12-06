# FilmLedger open film catalog

`recent-v1.json` contains only structured film labels, release years and public film identifiers from Wikidata. Wikidata structured data is CC0. No account, diary, or device data is included.

The scheduled action checks the nearby release window and recently changed Wikidata film entries. It retains earlier verified additions and skips conflicting identifiers. A failing source request leaves the last published version in place.
