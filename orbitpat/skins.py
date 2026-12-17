"""Skins: every colour, font and shape that the window uses.

A skin has to name every field, so a forgotten one fails at import. Pairs and triples are
gradients from the inside out, or from quiet to loud. The fonts all come with Noto, which the
window already needs.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Skin:
    title: str
    family: str
    scale: float  # of every text size
    radius: int  # of the button corners
    # Window
    bg: str
    margin: str  # around the window in full screen
    text: str
    body: str
    dim: str
    accent: str  # also the main button and the level bars
    live: str  # the moon, and the level bars while the microphone is on
    line: str
    menu: str
    surface: str  # the panel of the conversation
    raised: str  # on the panel: your words, and the chosen tab
    # Buttons. An empty edge draws no outline.
    button: str
    button_text: str
    primary_text: str
    off: str
    off_text: str
    edge: str
    # Picture
    aura: str
    stars: tuple
    sparkle: str
    orbit: tuple  # far half, near half
    rim: tuple
    planet: tuple
    visor: str
    face: tuple
    eyes: str
    smile: str
    mouth: str
    halo: str
    pulse: str
    rays: tuple
    trail: tuple

    def font(self, size, bold=False):
        return (self.family, -round(size * self.scale), "bold" if bold else "normal")


# fmt: off
SKINS = {
    "orbit": Skin(
        title="Orbit", family="Noto Sans", scale=1, radius=17,
        bg="#071425", margin="#071425", text="#f3faff", body="#d7e9f9", dim="#94afc8",
        accent="#66f2db", live="#ffd08a", line="#254158", menu="#1a3650",
        surface="#0c1f35", raised="#1d3d5a",
        button="#162e46", button_text="#f3faff", primary_text="#04202c", off="#102238", off_text="#658099", edge="",
        aura="#133c52", stars=("#52879e", "#25506b", "#78b8cf"), sparkle="#90cddd", orbit=("#5180a4", "#85cfe4"),
        rim=("#297e8a", "#123248"), planet=("#35baae", "#177092", "#11406c"), visor="#061b32",
        face=("#133d54", "#081931"), eyes="#a2fff1", smile="#66f2db", mouth="#8affeb", halo="#c59762",
        pulse="#16384e", rays=("#285676", "#a5ffed"), trail=("#264661", "#ffd487"),
    ),
    "night": Skin(
        title="Night", family="Noto Sans", scale=1, radius=17,
        bg="#000000", margin="#000000", text="#f0dfcc", body="#dcc8b2", dim="#a58f79",
        accent="#e59a55", live="#e8604c", line="#33271d", menu="#291e15",
        surface="#110c08", raised="#33261a",
        button="#211912", button_text="#ecd9c4", primary_text="#1d0f04", off="#120d09", off_text="#75665a", edge="",
        aura="#2a1809", stars=("#6b4f36", "#3d2c1e", "#94714f"), sparkle="#a88661", orbit=("#5e4630", "#a98157"),
        rim=("#7a4a22", "#1f1208"), planet=("#b8682f", "#7a3d1c", "#401e10"), visor="#0f0804",
        face=("#2e1b0e", "#120a05"), eyes="#ffc891", smile="#e59a55", mouth="#ffbd7d", halo="#8a4436",
        pulse="#2c1a0c", rays=("#5c3a1c", "#ffc48a"), trail=("#3a1a14", "#ff8a70"),
    ),
    "paper": Skin(
        title="Paper", family="Noto Serif", scale=1, radius=10,
        bg="#f6f0e3", margin="#f6f0e3", text="#2a241d", body="#3a332a", dim="#665b4d",
        accent="#9a3b20", live="#1d6580", line="#cdbfa5", menu="#efe4cf",
        surface="#fffaf0", raised="#ebdfc8",
        button="#e5dac4", button_text="#2a241d", primary_text="#fffaf0", off="#eee6d6", off_text="#8d8170", edge="",
        aura="#e8d8b8", stars=("#a8957a", "#c9b99c", "#7d6c55"), sparkle="#8d7a60", orbit=("#b5a386", "#6f5f4a"),
        rim=("#d69a78", "#ecdcc0"), planet=("#d9805c", "#c0694a", "#a65339"), visor="#8a3d26",
        face=("#fffaf0", "#f3e2c6"), eyes="#3a2a20", smile="#9a3b20", mouth="#7c2d18", halo="#6b9aab",
        pulse="#e6d3b3", rays=("#dcb898", "#9a3b20"), trail=("#cfd6d2", "#1d6580"),
    ),
    "terminal": Skin(
        title="Terminal", family="Noto Sans Mono", scale=1, radius=0,
        bg="#020a04", margin="#020a04", text="#b6ffc0", body="#8dfa9c", dim="#55b566",
        accent="#3dff6e", live="#ffb42e", line="#1c5a2b", menu="#0b2a12",
        surface="#04140a", raised="#0d3a18",
        button="#06180a", button_text="#9dffab", primary_text="#021006", off="#030d05", off_text="#3f7d4b",
        edge="#23803a",
        aura="#06240d", stars=("#2b8a40", "#16491f", "#4cc766"), sparkle="#4cc766", orbit=("#1f6b31", "#3fcf60"),
        rim=("#1a7a34", "#05200b"), planet=("#1fae48", "#0f6b2a", "#083d17"), visor="#010602",
        face=("#07280f", "#020c05"), eyes="#8dffa6", smile="#3dff6e", mouth="#6dff8f", halo="#9a6f22",
        pulse="#0a3014", rays=("#155c27", "#9dffb2"), trail=("#3d2f0e", "#ffc552"),
    ),
    "contrast": Skin(
        title="High contrast", family="Noto Sans", scale=1.15, radius=12,
        bg="#000000", margin="#000000", text="#ffffff", body="#ffffff", dim="#e6e6e6",
        accent="#ffe600", live="#00e5ff", line="#ffffff", menu="#2b2b2b",
        surface="#000000", raised="#2b2b2b",
        button="#000000", button_text="#ffffff", primary_text="#000000", off="#000000", off_text="#9c9c9c",
        edge="#ffffff",
        aura="#000000", stars=("#8c8c8c", "#5c5c5c", "#c4c4c4"), sparkle="#ffffff", orbit=("#a6a6a6", "#ffffff"),
        rim=("#000000", "#000000"), planet=("#ffe600", "#ffe600", "#ffe600"), visor="#000000",
        face=("#000000", "#000000"), eyes="#ffffff", smile="#ffe600", mouth="#ffffff", halo="#ffffff",
        pulse="#4d4500", rays=("#807300", "#ffffff"), trail=("#005c66", "#00e5ff"),
    ),
    "bubblegum": Skin(
        title="Bubblegum", family="Noto Sans", scale=1, radius=22,
        bg="#2b1050", margin="#2b1050", text="#fff5fd", body="#f6dcff", dim="#c9a8ea",
        accent="#ff86d3", live="#ffe45c", line="#573092", menu="#4d2490",
        surface="#371664", raised="#532696",
        button="#4f2490", button_text="#fff5fd", primary_text="#3b0a30", off="#371763", off_text="#9272bd", edge="",
        aura="#6a2a94", stars=("#ff9bdc", "#7ce8ff", "#ffe45c"), sparkle="#ffffff", orbit=("#9a63d8", "#7ce8ff"),
        rim=("#d45bb8", "#5c2488"), planet=("#ffa3de", "#f065bd", "#b83fa6"), visor="#8c2c8a",
        face=("#fff0fa", "#ffc4ea"), eyes="#5b1a6e", smile="#d4348f", mouth="#d4348f", halo="#ffb84d",
        pulse="#55217d", rays=("#8a3fae", "#7ce8ff"), trail=("#7a4a8c", "#fff08a"),
    ),
}
# fmt: on
