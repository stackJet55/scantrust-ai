# Pinned reference data

| File | Source | Used by |
|---|---|---|
| `public_suffix_list.dat` | https://publicsuffix.org/list/public_suffix_list.dat (MPL 2.0) | Registrable domains, R-03, R-10, R-15 |
| `confusables.txt` | https://www.unicode.org/Public/17.0.0/security/confusables.txt (Unicode License) | R-15 |

Versions and SHA-256 hashes are recorded in `../P1.1.json` and checked at load. A missing or
altered file makes the rules that need it "not assessed". It never counts as a clean result.
Updating a file is a policy change: publish a new policy version.
