"""One logo and one colour per species, so an animal is recognisable on the map and in lists at a glance.

Unknown species names still get a stable colour (from a hash of the name) and a paw icon, never a wrong animal.
"""
import hashlib

import config

# name (lowercase) -> (emoji logo, colour)
ICONS = {
    "tiger": ("🐅", "#f97316"), "leopard": ("🐆", "#eab308"), "lion": ("🦁", "#d97706"), "elephant": ("🐘", "#64748b"),
    "deer": ("🦌", "#a16207"), "bear": ("🐻", "#78350f"), "wild boar": ("🐗", "#7c2d12"), "fox": ("🦊", "#ea580c"),
    "wolf": ("🐺", "#475569"), "jackal": ("🐺", "#94a3b8"), "dog": ("🐕", "#0ea5e9"), "cat": ("🐈", "#ec4899"),
    "monkey": ("🐒", "#b45309"), "langur": ("🐒", "#6b7280"), "bird": ("🐦", "#06b6d4"), "peacock": ("🦚", "#0d9488"),
    "owl": ("🦉", "#92400e"), "reptile": ("🦎", "#16a34a"), "snake": ("🐍", "#15803d"), "crocodile": ("🐊", "#166534"),
    "rhino": ("🦏", "#57534e"), "buffalo": ("🐃", "#3f3f46"), "bison": ("🦬", "#44403c"), "cow": ("🐄", "#a8a29e"),
    "horse": ("🐴", "#92400e"), "sheep": ("🐑", "#d6d3d1"), "goat": ("🐐", "#a3a3a3"), "rabbit": ("🐇", "#f472b6"),
    "squirrel": ("🐿️", "#c2410c"), "bat": ("🦇", "#4c1d95"), "zebra": ("🦓", "#1f2937"), "giraffe": ("🦒", "#ca8a04"),
}
UNKNOWN_ICON = ("❓", "#9ca3af")


def icon_for(species):
    """(emoji, colour) for a species name."""
    name = (species or "").strip().lower()
    if name in (config.UNKNOWN_LABEL.lower(), "unknown", ""):
        return UNKNOWN_ICON
    if name in ICONS:
        return ICONS[name]
    colour = "#" + hashlib.md5(name.encode()).hexdigest()[:6]            # stable colour for species we have no logo for
    return "🐾", colour


def marker_html(species, size=40):
    """Round badge: species colour ring with its logo inside (used as a Leaflet DivIcon)."""
    emoji, colour = icon_for(species)
    return (f"<div style='width:{size}px;height:{size}px;border-radius:50%;background:#fff;border:4px solid {colour};"
            f"display:flex;align-items:center;justify-content:center;font-size:{int(size * .55)}px;line-height:1;"
            f"box-shadow:0 2px 6px rgba(0,0,0,.45)'>{emoji}</div>")


def label(species):
    emoji, _ = icon_for(species)
    return f"{emoji} {species or 'Unknown'}"
