# Office images

Pictures for the 3D office. `demo-data.json` → `settings` lists them:

- `wall_images`: the framed pictures on the room walls (cycled across rooms)
- `screen_images`: the desk screens of sleeping agents (one per desk, in turn)

| File                  | Used on                   | Shown as                   |
|-----------------------|---------------------------|----------------------------|
| `accenture-logo.png`  | wall frames, desk screens | logo, fitted with a margin |
| `roche-logo.png`      | wall frames, desk screens | logo, fitted with a margin |
| `accenture-1.jpg`     | wall frames               | photo, fills the frame     |
| `ultracu.png`         | wall frames               | team logo (none yet: a "UltraCU" text sign is shown) |

- While a file is missing, its `label` (and `sub`) is shown as a text sign instead.
- Wall frames are portrait (about 3:4); desk screens are wide (about 16:7). Logos on a white or transparent background look best.
- Image files in this folder are git-ignored on purpose: company logos and photos stay out of the repository.

## Sources (downloaded from Wikimedia Commons)

- `accenture-logo.png`: https://commons.wikimedia.org/wiki/File:Accenture.svg (trademark of Accenture)
- `roche-logo.png`: https://commons.wikimedia.org/wiki/File:Hoffmann-La_Roche_logo.svg (trademark of F. Hoffmann-La Roche)
- `accenture-1.jpg`: https://commons.wikimedia.org/wiki/File:Accenture_Argentina.jpg, photo by Roberto Fiadone, CC BY-SA 4.0

For anything shown outside the team, prefer the official files from the company brand portal.
