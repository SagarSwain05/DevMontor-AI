"""Disclosure and explicit per-workspace consent for Reflex Cloud AI calls."""
import reflex as rx

from codementor.deployment import reflex_cloud_mode
from codementor.state import State
from codementor.components.theme import COLORS


def cloud_privacy_notice() -> rx.Component:
    if not reflex_cloud_mode():
        return rx.box()
    return rx.box(
        rx.hstack(
            rx.icon("shield_alert", size=18, color=COLORS["accent_yellow"]),
            rx.vstack(
                rx.text("Hosted AI privacy notice", color=COLORS["text_primary"],
                        font_size="13px", font_weight="700"),
                rx.text(
                    "This app runs on Reflex Cloud. If enabled, your code and questions are sent to Groq for Qwen inference; documents and questions used by hybrid RAG are sent to Google's Gemini Embeddings API. Google's free API tier may use submitted content to improve its products. Do not submit confidential or proprietary code. Static analysis stays on this server. Uploaded files and workspace data use temporary hosted storage. Re-upload files added before consent to index them.",
                    color=COLORS["text_secondary"], font_size="11px", line_height="1.5",
                ),
                rx.text(
                    rx.cond(State.cloud_external_ai_consent,
                            "External AI processing is enabled for this browser session.",
                            "External AI is blocked until you enable it."),
                    color=COLORS["text_muted"], font_size="11px"),
                spacing="1", align="start", flex="1",
            ),
            rx.button(
                rx.cond(State.cloud_external_ai_consent, "Disable hosted AI", "Allow hosted AI"),
                on_click=State.toggle_cloud_external_ai_consent,
                color_scheme=rx.cond(State.cloud_external_ai_consent, "gray", "blue"),
                variant="soft", size="1", flex_shrink="0",
                aria_label="Toggle external AI processing consent for this browser session",
            ),
            align="start", spacing="3", width="100%",
        ),
        background=COLORS["bg_secondary"],
        border=f"1px solid {COLORS['border']}",
        border_left=f"3px solid {COLORS['accent_yellow']}",
        border_radius="8px", padding="12px 16px",
        position="fixed", top="64px", left="max(12px, calc((100vw - 760px) / 2))",
        width="min(760px, calc(100vw - 24px))", z_index="1200",
        box_shadow="0 12px 32px rgba(0,0,0,0.42)",
        role="note", aria_label="Hosted AI privacy notice",
    )
