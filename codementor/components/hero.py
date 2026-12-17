"""Hero section component for the DevMentor-AI landing page."""

import reflex as rx
from codementor.components.theme import COLORS


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hex_to_rgb(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"{r},{g},{b}"


def _stat_item(value: str, label: str) -> rx.Component:
    return rx.vstack(
        rx.text(value, font_size="24px", font_weight="800",
                color=COLORS["text_primary"], line_height="1"),
        rx.text(label, font_size="11px", font_weight="500",
                color=COLORS["text_muted"], text_align="center"),
        spacing="1",
        align="center",
    )


def _badge_dot(color: str) -> rx.Component:
    return rx.box(
        width="7px", height="7px",
        background=color,
        border_radius="50%",
        animation="pulse 2s infinite",
    )


def _feature_pill(icon: str, label: str, color: str) -> rx.Component:
    return rx.hstack(
        rx.icon(icon, size=13, color=color),
        rx.text(label, font_size="12px", font_weight="500",
                color=COLORS["text_secondary"]),
        spacing="2",
        align="center",
        background=COLORS["bg_tertiary"],
        border=f"1px solid {COLORS['border']}",
        border_radius="20px",
        padding="5px 12px",
    )


# ── Capability preview (no simulated analysis output) ─────────────────────────
def _capability_row(icon: str, title: str, detail: str, color: str) -> rx.Component:
    return rx.hstack(
        rx.box(rx.icon(icon, size=16, color=color), padding="9px",
               background=f"{color}18", border_radius="9px", flex_shrink="0"),
        rx.vstack(
            rx.text(title, font_size="13px", font_weight="600", color=COLORS["text_primary"]),
            rx.text(detail, font_size="11px", color=COLORS["text_muted"], line_height="1.45"),
            spacing="1", align="start", min_width="0",
        ),
        spacing="3", align="center", width="100%", padding="10px 0",
        border_bottom=f"1px solid {COLORS['border']}",
    )


def _code_window() -> rx.Component:
    """Show real product capabilities without fabricated code-analysis results."""
    return rx.box(
        rx.vstack(
            rx.hstack(
                rx.box(width="9px", height="9px", border_radius="50%", background="#3fb950"),
                rx.text("YOUR WORKSPACE", font_size="10px", font_weight="700",
                        letter_spacing="1px", color=COLORS["text_muted"]),
                spacing="2", align="center", width="100%",
            ),
            rx.heading("One place to keep moving", size="5", color=COLORS["text_primary"]),
            rx.text("Use the tools you need, with results from your actual code and sources.",
                    font_size="12px", color=COLORS["text_secondary"], line_height="1.6"),
            _capability_row("search", "Analyze code", "Lint, security, and complexity checks", "#58a6ff"),
            _capability_row("bot", "Ask your mentor", "Get practical help with your code", "#bc8cff"),
            _capability_row("search", "Search project knowledge", "Hybrid BM25 and vector retrieval with citations", "#3fb950"),
            spacing="2", align="start", width="100%",
        ),
        width="100%", max_width="440px", padding="24px",
        background=COLORS["bg_secondary"], border=f"1px solid {COLORS['border']}",
        border_radius="16px", box_shadow="0 24px 64px rgba(0,0,0,0.28)",
    )


# ── Main Hero component ───────────────────────────────────────────────────────

def hero() -> rx.Component:
    return rx.box(
        rx.box(
            # ── Left column — text ────────────────────────────────────────
            rx.vstack(
                # Status badge
                rx.hstack(
                    _badge_dot("#3fb950"),
                    rx.text("Ollama-powered tools · Code review · Hybrid RAG",
                            font_size="12px", font_weight="500",
                            color=COLORS["text_secondary"]),
                    spacing="2",
                    align="center",
                    background="rgba(63,185,80,0.08)",
                    border="1px solid rgba(63,185,80,0.25)",
                    border_radius="20px",
                    padding="5px 14px",
                    width="fit-content",
                ),

                # Headline
                rx.heading(
                    "Understand. Debug. Improve. Grow.",
                    size="8",
                    color=COLORS["text_primary"],
                    font_weight="800",
                    line_height="1.05",
                    letter_spacing="-1px",
                    max_width="600px",
                ),

                # Description
                rx.text(
                    "A practical coding mentor for review, debugging, and learning. Run real "
                    "checks on your code, ask Ollama-powered questions, and query project "
                    "knowledge with cited hybrid retrieval.",
                    font_size="16px",
                    color=COLORS["text_secondary"],
                    line_height="1.75",
                    max_width="480px",
                ),

                # Feature pills
                rx.hstack(
                    _feature_pill("bug",           "Bug Detection",   "#f85149"),
                    _feature_pill("shield_check",  "Security Scan",   "#d29922"),
                    _feature_pill("bot",           "AI Chat",         "#bc8cff"),
                    wrap="wrap",
                    spacing="2",
                ),
                rx.hstack(
                    _feature_pill("bar_chart_2",   "Complexity",      "#3fb950"),
                    _feature_pill("git_branch",    "Control Flow",    "#58a6ff"),
                    _feature_pill("git_branch",        "GitHub Import",   "#8b949e"),
                    wrap="wrap",
                    spacing="2",
                ),

                # CTA Buttons
                rx.hstack(
                    rx.link(
                        rx.button(
                            rx.icon("play", size=16),
                            "Start Mentoring",
                            size="3",
                            color_scheme="blue",
                            variant="solid",
                            font_size="15px",
                            font_weight="600",
                            height="46px",
                            padding="0 28px",
                            border_radius="8px",
                            _hover={
                                "opacity": "0.9",
                                "transform": "translateY(-1px)",
                                "box_shadow": "0 8px 24px rgba(88,166,255,0.35)",
                            },
                            transition="all 0.2s ease",
                        ),
                        href="/analyze",
                    ),
                    rx.link(
                        rx.button(
                            rx.icon("eye", size=16),
                            "Explore the project",
                            size="3",
                            variant="outline",
                            color=COLORS["text_secondary"],
                            border_color=COLORS["border"],
                            font_size="15px",
                            height="46px",
                            padding="0 24px",
                            border_radius="8px",
                            _hover={
                                "border_color": COLORS["accent_blue"],
                                "color": COLORS["accent_blue"],
                                "background": "rgba(88,166,255,0.06)",
                            },
                            transition="all 0.2s ease",
                        ),
                        href="/about",
                    ),
                    spacing="3",
                ),



                spacing="6",
                align="start",
                width="100%",
                max_width="520px",
            ),

            # ── Right column — code window ────────────────────────────────
            rx.box(
                _code_window(),
                display=rx.breakpoints({"0px": "none", "768px": "flex"}),
                align_items="center",
                justify_content="flex-end",
                flex="1",
                padding_left="40px",
            ),

            display="flex",
            flex_direction=rx.breakpoints({"0px": "column", "768px": "row"}),
            align_items="center",
            justify_content="space-between",
            gap="48px",
            max_width="1200px",
            margin="0 auto",
            padding_x=rx.breakpoints({"0px": "22px", "768px": "40px", "1024px": "48px"}),
            padding_y=rx.breakpoints({"0px": "52px", "768px": "64px", "1024px": "80px"}),
            width="100%",
        ),

        width="100%",
        background=COLORS["bg_primary"],
        position="relative",
        overflow="hidden",
        # Subtle radial glow behind hero
        _before={
            "content": "''",
            "position": "absolute",
            "top": "-200px",
            "left": "50%",
            "transform": "translateX(-50%)",
            "width": "800px",
            "height": "600px",
            "background": "radial-gradient(ellipse, rgba(88,166,255,0.06) 0%, transparent 70%)",
            "pointer_events": "none",
        },
    )
