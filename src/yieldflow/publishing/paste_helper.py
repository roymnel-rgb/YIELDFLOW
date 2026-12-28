"""Copy-and-paste helper: a small window that puts listing fields on the clipboard.

For marketplaces with no product API (Payhip, Ko-fi). The owner signs in, clicks
each field and pastes in his own browser. This window never types, clicks, or
touches a browser or website, because Ko-fi's terms forbid "bots or other
automatic means" (more.ko-fi.com/terms, checked 2026-12-19).
See docs/PASTE_HELPER.md.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path


def load_fields(folder: Path) -> list[tuple[str, str]]:
    """(label, text) pairs in the order the product forms ask for them."""
    data = json.loads((folder / "listing.json").read_text())
    out = [("Title", data["title"]), ("Price", f"{data['price']:.2f}"), ("Description", data["description"])]
    for name in data["files"]:
        out.append((f"File to upload: {name}", str(folder / "upload-these-files" / name)))
    out.append(("Cover image", str(folder / data["cover_image"])))
    out += [(f"Picture of the inside {i}", str(folder / name)) for i, name in enumerate(data.get("more_images", []), 1)]
    out.append(("Tags", ", ".join(data["tags"])))
    return out


class Copier:
    """Which field is next. Separate from the window so it can be tested."""

    def __init__(self, fields: list[tuple[str, str]], set_clipboard):
        self.fields = fields
        self.set_clipboard = set_clipboard
        self.next = 0

    def copy(self, i: int | None = None) -> str:
        i = self.next if i is None else i
        label, text = self.fields[i]
        self.set_clipboard(text)
        self.next = min(i + 1, len(self.fields))
        return label

    @property
    def done(self) -> bool:
        return self.next >= len(self.fields)


def show(folder: Path, on_link=None) -> None:
    """Open the window. ``on_link(url)`` records the Payhip link and returns a message."""
    import tkinter as tk

    fields = load_fields(folder)
    root = tk.Tk()
    root.title("YieldFlow: copy and paste")
    root.attributes("-topmost", True)  # stays above the browser

    def set_clipboard(text: str) -> None:
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update()

    copier = Copier(fields, set_clipboard)
    status = tk.StringVar(value="Click a button here, then click the box in your browser and press Ctrl+V.")
    big = tk.Button(root, font=("", 13, "bold"), pady=8)
    rows: list[tk.Button] = []

    def refresh() -> None:
        big.config(text="All copied" if copier.done else f"Copy next: {fields[copier.next][0]}",
                   state="disabled" if copier.done else "normal")

    def copy(i: int | None = None) -> None:
        n = copier.next if i is None else i
        label = copier.copy(i)
        rows[n].config(text=f"✓ {label}")
        status.set(f"Copied: {label}. Paste it with Ctrl+V.")
        refresh()

    big.config(command=copy)
    big.pack(fill="x", padx=12, pady=(12, 6))
    for i, (label, _) in enumerate(fields):
        b = tk.Button(root, text=label, anchor="w", command=lambda i=i: copy(i))
        b.pack(fill="x", padx=12, pady=1)
        rows.append(b)
    tk.Label(root, text="For files and the cover: in the browser's file window press Ctrl+L, then Ctrl+V and Enter.",
             wraplength=380, justify="left").pack(padx=12, pady=(8, 0), anchor="w")
    tk.Button(root, text="Open the product folder",
              command=lambda: subprocess.Popen(["xdg-open", str(folder)])).pack(padx=12, pady=6, anchor="w")
    if on_link:
        tk.Label(root, text="When it's live on Payhip, paste its link here:").pack(padx=12, anchor="w")
        link = tk.Entry(root)
        link.pack(fill="x", padx=12)

        def save() -> None:
            try:
                status.set(on_link(link.get().strip()))
            except (ValueError, KeyError) as exc:
                status.set(f"Not saved: {exc}")

        tk.Button(root, text="Save Payhip link", command=save).pack(padx=12, pady=6, anchor="w")
    tk.Label(root, textvariable=status, wraplength=380, justify="left", fg="#2F5D62").pack(padx=12, pady=(4, 12), anchor="w")
    refresh()
    root.mainloop()
