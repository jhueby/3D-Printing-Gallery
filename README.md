# 3D Printing Gallery

A web page for your own 3D-print files. Turn each model, cut it open, measure it, and see what you have printed. If you have a Bambu Lab printer, it follows the prints by itself.

![The gallery with the bundled example parts](docs/gallery.jpg)

![A model cut open in the viewer](docs/model.jpg)

## Start it

You need Python 3.11 or newer.

    pip install -r requirements.txt
    python server.py

Open http://127.0.0.1:8101. It starts with a few example parts. To see your own, put `.3mf` and `.stl` files in `library/`, or point it at a folder you already have:

    GALLERY_LIBRARY=/path/to/models python server.py

In PowerShell:

    $env:GALLERY_LIBRARY = "D:\Models"; python server.py

It checks that folder every minute and never changes anything in it.

## What it does

- **3D viewer.** Drag to turn, scroll or pinch to zoom, right-drag to move. Seven fixed views, a cut-away slider on any axis, and a measuring tool that snaps to corners.
- **Real holes.** Parts that use the slicer's negative volumes are shown with the material removed.
- **Print facts.** Size, print time, filament and supports come from files sliced in Bambu Studio or OrcaSlicer. Plain STL and 3MF files show size only.
- **Print tracking.** Every model is marked printed, partly printed, not printed, failed or printing now. The + and - buttons correct the count by hand.
- **Pieces and versions.** One design can have several pieces, and each piece can have several versions.
- **Copy ID.** Copies something like `Rail clip, Clip, version 2 of 2 [print:rail-clip/4857db3bacf9]`, handy for telling an assistant or a friend exactly which model you mean. Paste it into the search box, or run `python find.py "print:rail-clip"` to get the file path.
- **Print next, retire, notes.** Saved on the server, so they are the same on every device.
- **Phone layout.** Tabs at the bottom, a full-screen viewer with a pull-up details sheet, and pinch, two-finger move and double-tap. On an iPhone, use Share, Add to Home Screen to open it like an app.

## Follow a Bambu Lab printer

Copy `.env.example` to `.env` and fill in the printer's address, serial number and access code. All three are on the printer's screen.

The link is local and read-only. `printer.py` asks for a status report and listens; it has no code to start, stop, move or heat anything. A finished print is matched to a model by file name, so slice files into your library folder and print them under the same name.

It has been tested on an X2D. Other models use the same service but are untested.

## Name and group your models

Add a `designs.json` to your library folder. Everything in it is optional, and files you don't list still show up under "New".

```json
{
  "designs": [
    {
      "id": "rail-clip",
      "title": "Rail clip",
      "group": "Desk",
      "blurb": "Snaps onto a 22 mm rail.",
      "pieces": [
        {"name": "Clip", "want": 4, "files": ["rail_clip_v1.stl", "rail_clip_v2.stl"]}
      ]
    }
  ],
  "past_prints": [
    {"file": "rail_clip_v1.stl", "when": "2026-12-01", "result": "printed", "note": "Mouth too tight"}
  ],
  "unsure": ["desk_hook.stl"],
  "ignore": ["old/"]
}
```

- `files`: oldest first; the last one is the current version. `"plate.3mf#lid"` shows only the objects on that plate whose name matches `lid`.
- `want`: how many copies you need. Use 0 for an optional piece.
- A design with one piece can use `"files": [...]` directly.
- `hold`: text that marks a design as on hold, with the reason.
- `unsure`: prints whose result you don't know. The page asks.

Restart the server after editing it.

## Settings

| Variable | Default | |
|---|---|---|
| `GALLERY_LIBRARY` | `library/` | Folder with your models |
| `GALLERY_DATA` | `data/` | Converted models, pictures, print history and your marks |
| `GALLERY_PORT` | `8101` | |
| `GALLERY_BIND` | `127.0.0.1` | Address to listen on |
| `GALLERY_HOSTS` | this PC only | Host names the server answers to, separated by commas |
| `GALLERY_ENV` | `.env` | File with the printer's details |
| `GALLERY_ACCESS_TEAM`, `GALLERY_ACCESS_AUD`, `GALLERY_ACCESS_EMAILS` | off | Require a Cloudflare Access sign-in, see below |

**There is no login of its own.** By default only your own computer can open the page. If you change `GALLERY_BIND` to reach it from elsewhere, anyone who can reach that address can see your models and change your marks, so put it behind something that asks who they are.

Cloudflare Access is supported directly. Set your team address (`yourteam.cloudflareaccess.com`), the Access app's audience tag, and the emails allowed in. The server then checks Cloudflare's signature on every request, so opening it by its local address doesn't get around the login.

Back up `data/marks.json` (your counts, notes and plans) and `data/runs.json` (print history). The rest is rebuilt when needed.

## Good to know

- The first conversion can be slow for parts with many threaded holes cut out of them: minutes instead of seconds. It happens once per file.
- Very large models are thinned to about 160,000 triangles for viewing. Measurements on those are close, not exact.
- `python check.py` compares the converted volume of parts with cut-outs against an independent estimate.

## Tests

    python -m unittest discover tests

## License

MIT. Not affiliated with Bambu Lab.
