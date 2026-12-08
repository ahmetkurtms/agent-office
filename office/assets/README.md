# Office images

Pictures for the 3D office. `demo-data.json` → `settings` lists them:

- `wall_images`: the framed pictures on the room walls, two per room in this order
- `screen_images`: the desk screens of sleeping agents (one per desk, in turn)

An item is a path or `{ src, fit, focus, caption, label, sub }`: `fit: "cover"` fills the frame (photos), otherwise the
picture is fitted with a margin (logos); `focus: [x, y]` (0–1) picks the part of a photo kept when it is cropped;
`caption` is written along the bottom; `label` (and `sub`) is shown as a text sign while the file is missing, which is
how the UltraCU sign is made (add `ultracu.png` to replace it with a team logo).

Frames are portrait (about 3:4); desk screens are wide (about 16:7).

## Sources

All from Wikimedia Commons. The logos are trademarks of their companies. The photos are under the licenses below,
which require naming the author and the license when they are shared.

| File | Source | Author, license |
|---|---|---|
| `accenture-logo.png` | https://commons.wikimedia.org/wiki/File:Accenture.svg | Accenture (trademark) |
| `roche-logo.png` | https://commons.wikimedia.org/wiki/File:Hoffmann-La_Roche_logo.svg | F. Hoffmann-La Roche (trademark) |
| `accenture-buenos-aires.jpg` | https://commons.wikimedia.org/wiki/File:Accenture_Argentina.jpg | Roberto Fiadone, CC BY-SA 4.0 |
| `accenture-hyderabad.jpg` | https://commons.wikimedia.org/wiki/File:Accenture_office_building_in_Gachibowli_(August_2019).jpg | iMahesh, CC BY-SA 4.0 |
| `accenture-istanbul.jpg` | https://commons.wikimedia.org/wiki/File:Istanbul_Levent_skyline.jpg (Levent, Istanbul's business district) | ampersandyslexia, CC BY 2.0 |
| `roche-basel-towers.jpg` | https://commons.wikimedia.org/wiki/File:Basel,_de_Roche_Turm_Bau_1%2B2_IMG_1617_2022-05-15_14.19_(cropped).jpg | Michielverbeek, CC BY-SA 4.0 |
| `roche-basel-evening.jpg` | https://commons.wikimedia.org/wiki/File:Basel_-_Roche-Turm_mit_Stadtansicht_bei_Abenddämmerung.jpg | Taxiarchos228, Free Art License 1.3 |

The photos are scaled down to 1280 px wide; otherwise unchanged.
