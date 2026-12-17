"""Compact score summary shared by the workspace and results panel."""
import reflex as rx
from codementor.state import State
from codementor.components.theme import COLORS


_LABELS = {
    "correctness": "Correctness",
    "security": "Security",
    "maintainability": "Maintainability",
    "readability": "Readability and style",
    "complexity": "Complexity",
}


def _category_row(key: str) -> rx.Component:
    status = State.quality_category_status[key]
    score = State.quality_category_scores[key]
    return rx.cond(
        status == "available",
        rx.vstack(
            rx.hstack(
                rx.text(_LABELS[key], font_size="11px", color=COLORS["text_secondary"], flex="1"),
                rx.text(score, "/100", font_size="11px", font_weight="600", color=COLORS["text_primary"]),
                rx.text(f"{ {'correctness':30,'security':25,'maintainability':20,'readability':15,'complexity':10}[key] }%",
                        font_size="10px", color=COLORS["text_muted"]),
                width="100%", align="center",
            ),
            rx.progress(value=score, max=100, color_scheme="blue", size="1"),
            width="100%", spacing="1",
        ),
        rx.hstack(
            rx.text(_LABELS[key], font_size="11px", color=COLORS["text_secondary"], flex="1"),
            rx.text("Not available", font_size="10px", color=COLORS["text_muted"]),
            width="100%",
        ),
    )


def quality_score_summary(*, compact: bool = False) -> rx.Component:
    ring = rx.box(
        rx.cond(
            State.quality_score_status == "available",
            rx.vstack(
                rx.text(State.quality_score, font_size="18px", font_weight="700", color=COLORS["text_primary"]),
                rx.text(State.quality_grade, font_size="10px", color=COLORS["accent_blue"]),
                spacing="0", align="center",
            ),
            rx.text(rx.cond(State.quality_score_status == "analyzing", "…", "—"),
                    font_size="17px", color=COLORS["text_muted"]),
        ),
        width="58px", height="58px", border_radius="50%",
        border="3px solid #58a6ff", display="flex", align_items="center",
        justify_content="center", flex_shrink="0",
        aria_label="Overall deterministic code quality score",
    )
    header = rx.hstack(
        ring,
        rx.vstack(
            rx.text("Code Quality", font_size="12px", font_weight="600", color=COLORS["text_primary"]),
            rx.text(State.quality_score_display, font_size="11px", color=COLORS["text_secondary"]),
            rx.text("Static score; not proof of correctness or security.",
                    font_size="10px", color=COLORS["text_muted"], white_space="normal"),
            spacing="1", align="start", min_width="0",
        ),
        spacing="3", align="center", width="100%",
    )
    if compact:
        return rx.box(header, padding="6px 10px", width="100%")
    return rx.box(
        rx.vstack(
            header,
            rx.cond(
                State.quality_score_status == "not_analyzed",
                rx.text("Run Analyze to calculate a reproducible score.", font_size="11px", color=COLORS["text_muted"]),
                rx.vstack(*[_category_row(key) for key in _LABELS], spacing="2", width="100%"),
            ),
            rx.text("Weights: correctness 30% · security 25% · maintainability 20% · style 15% · complexity 10%.",
                    font_size="10px", color=COLORS["text_muted"], white_space="normal"),
            rx.text("Static analysis: ", State.analysis_duration_ms, " ms",
                    font_size="10px", color=COLORS["text_muted"]),
            rx.text("Severity: ", State.quality_severity_counts["error"], " errors · ",
                    State.quality_severity_counts["warning"], " warnings · ",
                    State.quality_severity_counts["info"], " informational findings",
                    font_size="10px", color=COLORS["text_muted"]),
            rx.scroll_area(
                rx.vstack(rx.foreach(State.quality_explanations, lambda item: rx.text(
                    item, font_size="10px", color=COLORS["text_muted"], white_space="normal"
                )), width="100%", spacing="1"),
                max_height="72px",
            ),
            spacing="2", width="100%",
        ),
        padding="10px 12px", border=f"1px solid {COLORS['border']}",
        border_radius="7px", background=COLORS["bg_secondary"], width="100%",
    )
