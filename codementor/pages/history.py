"""History page — grid of saved code snippets."""

import reflex as rx
from codementor.state import State
from codementor.components.navbar import navbar, notification_toast
from codementor.components.theme import COLORS


def score_badge(snippet: dict) -> rx.Component:
    return rx.badge(
        rx.hstack(
            rx.icon("award", size=11),
            rx.text(snippet["style_score"], "/100"),
            spacing="1",
        ),
        color_scheme=snippet["score_color"],
        variant="soft",
        font_size="11px",
    )


def snippet_card(snippet: dict) -> rx.Component:
    return rx.box(
        rx.vstack(
            # Card header
            rx.hstack(
                rx.hstack(
                    rx.icon("file_code", size=14, color=COLORS["accent_blue"]),
                    rx.text(
                        snippet["title"],
                        font_size="13px",
                        font_weight="600",
                        color=COLORS["text_primary"],
                        overflow="hidden",
                        text_overflow="ellipsis",
                        white_space="nowrap",
                        max_width="160px",
                    ),
                    spacing="2",
                    align="center",
                ),
                rx.spacer(),
                rx.badge(
                    snippet["language"],
                    color_scheme="blue",
                    variant="soft",
                    font_size="11px",
                ),
                align="center",
                width="100%",
            ),

            # Code preview
            rx.box(
                rx.code(
                    snippet["code"],
                    display="block",
                    white_space="pre",
                    font_size="11px",
                    font_family="monospace",
                    color=COLORS["text_secondary"],
                    overflow="hidden",
                    max_height="80px",
                    text_overflow="ellipsis",
                ),
                background=COLORS["bg_primary"],
                border=f"1px solid {COLORS['border']}",
                border_radius="4px",
                padding="8px",
                width="100%",
                overflow="hidden",
            ),

            # Stats row
            rx.hstack(
                score_badge(snippet),
                rx.cond(
                    snippet["has_errors"],
                    rx.badge(
                        rx.hstack(
                            rx.icon("circle_x", size=11),
                            rx.text(snippet["error_count"], " errors"),
                            spacing="1",
                        ),
                        color_scheme="red",
                        variant="soft",
                        font_size="11px",
                    ),
                    rx.badge(
                        rx.hstack(
                            rx.icon("circle_check", size=11),
                            rx.text("No errors"),
                            spacing="1",
                        ),
                        color_scheme="green",
                        variant="soft",
                        font_size="11px",
                    ),
                ),
                rx.spacer(),
                rx.text(
                    snippet["date_display"],
                    font_size="11px",
                    color=COLORS["text_muted"],
                ),
                spacing="2",
                align="center",
                width="100%",
            ),

            # Action buttons
            rx.hstack(
                rx.link(
                    rx.button(
                        rx.icon("external_link", size=12),
                        "Open in Editor",
                        size="1",
                        color_scheme="blue",
                        variant="soft",
                        on_click=State.load_snippet_into_editor(
                            snippet["code"],
                            snippet["language"],
                            snippet["title"],
                        ),
                        width="100%",
                    ),
                    href="/analyze",
                    width="100%",
                ),
                rx.icon_button(
                    rx.icon("trash_2", size=13),
                    on_click=State.delete_snippet(snippet["id"]),
                    size="1",
                    variant="ghost",
                    color=COLORS["text_muted"],
                    _hover={"color": COLORS["accent_red"],
                            "background": "rgba(248,81,73,0.1)"},
                ),
                spacing="2",
                align="center",
                width="100%",
            ),

            spacing="3",
            width="100%",
        ),
        background=COLORS["bg_secondary"],
        border=f"1px solid {COLORS['border']}",
        border_radius="8px",
        padding="16px",
        _hover={
            "border_color": COLORS["accent_blue"],
            "box_shadow": "0 4px 16px rgba(0,0,0,0.3)",
        },
        transition="all 0.2s ease",
    )


def empty_history() -> rx.Component:
    return rx.vstack(
        rx.icon("clock", size=48, color=COLORS["text_muted"]),
        rx.heading("No saved snippets yet",
                   size="5", color=COLORS["text_secondary"]),
        rx.text("Analyze some code and click 💾 Save Snippet to see it here.",
                font_size="14px", color=COLORS["text_muted"],
                text_align="center", max_width="380px"),
        rx.link(
            rx.button(
                rx.icon("play", size=16),
                "Start Analyzing",
                size="2",
                color_scheme="blue",
                variant="solid",
            ),
            href="/analyze",
        ),
        spacing="4",
        align="center",
        padding_top="80px",
    )


def audit_issue_row(issue: dict) -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.badge(issue["severity"], color_scheme=rx.cond(
                issue["severity"] == "error", "red",
                rx.cond(issue["severity"] == "warning", "yellow", "blue")),
                variant="soft", size="1"),
            rx.badge(issue["code"], color_scheme="gray", variant="outline", size="1"),
            rx.text("Line ", issue["line"], ": ", issue["message"],
                    font_size="12px", color=COLORS["text_secondary"], white_space="normal"),
            spacing="2", align="start", width="100%", flex_wrap="wrap",
        ),
        width="100%", padding="7px 0", border_bottom=f"1px solid {COLORS['border']}",
    )


def audit_card(audit: dict) -> rx.Component:
    return rx.box(
        rx.vstack(
            rx.hstack(
                rx.icon("file_search", size=15, color=COLORS["accent_blue"]),
                rx.text(audit["filename"], font_size="13px", font_weight="600",
                        color=COLORS["text_primary"], overflow="hidden",
                        text_overflow="ellipsis", white_space="nowrap", flex="1"),
                rx.badge(audit["language"], color_scheme="blue", variant="soft", size="1"),
                spacing="2", width="100%", align="center",
            ),
            rx.text(audit["date_display"], font_size="11px", color=COLORS["text_muted"]),
            rx.hstack(
                rx.badge("Quality: ", audit["quality_score_display"],
                         color_scheme="purple", variant="soft"),
                rx.badge("Errors: ", audit["error_count"], color_scheme="red", variant="soft"),
                rx.badge("Warnings: ", audit["warning_count"], color_scheme="yellow", variant="soft"),
                spacing="2", flex_wrap="wrap",
            ),
            rx.hstack(
                rx.button("Inspect", on_click=State.inspect_audit(audit["audit_id"]),
                          size="1", color_scheme="blue", variant="soft"),
                rx.cond(
                    State.audit_delete_pending_id == audit["audit_id"],
                    rx.hstack(
                        rx.text("Delete this audit?", font_size="11px", color=COLORS["accent_red"]),
                        rx.button("Confirm", on_click=State.confirm_delete_audit(audit["audit_id"]),
                                  size="1", color_scheme="red"),
                        rx.button("Cancel", on_click=State.cancel_delete_audit,
                                  size="1", variant="outline"),
                        spacing="1", align="center", flex_wrap="wrap",
                    ),
                    rx.button("Delete", on_click=State.request_delete_audit(audit["audit_id"]),
                              size="1", color_scheme="red", variant="outline"),
                ),
                spacing="2", align="center", flex_wrap="wrap", width="100%",
            ),
            spacing="3", width="100%", align="start",
        ),
        padding="14px", border=f"1px solid {COLORS['border']}",
        border_radius="8px", background=COLORS["bg_secondary"],
    )


def audit_detail() -> rx.Component:
    return rx.cond(
        State.has_selected_audit,
        rx.vstack(
            rx.hstack(
                rx.vstack(
                    rx.heading(State.selected_audit["filename"], size="4",
                               color=COLORS["text_primary"]),
                    rx.text(State.selected_audit["created_at"], font_size="11px",
                            color=COLORS["text_muted"]),
                    spacing="1", align="start",
                ),
                rx.spacer(),
                rx.button("Open in Editor", on_click=State.load_audit_into_editor,
                          size="1", color_scheme="blue", variant="soft"),
                rx.icon_button(rx.icon("x", size=13), on_click=State.close_audit_inspection,
                               size="1", variant="ghost", aria_label="Close audit detail"),
                width="100%", align="center", flex_wrap="wrap",
            ),
            rx.hstack(
                rx.badge(State.selected_audit["language"], color_scheme="blue", variant="soft"),
                rx.badge("Quality ", State.selected_audit["quality_score_display"],
                         color_scheme="purple", variant="soft"),
                rx.badge("ID ", State.selected_audit["audit_id"], color_scheme="gray", variant="outline"),
                spacing="2", flex_wrap="wrap",
            ),
            rx.text("Scoring algorithm: ", State.selected_audit["quality_algorithm_version"],
                    " · Static analysis: ", State.selected_audit["analysis_duration_ms"], " ms",
                    font_size="11px", color=COLORS["text_muted"]),
            rx.vstack(
                rx.foreach(State.selected_audit_quality_rows, lambda row: rx.hstack(
                    rx.text(row["label"], font_size="11px", color=COLORS["text_secondary"], flex="1"),
                    rx.text(row["score_display"], font_size="11px", color=COLORS["text_primary"]),
                    rx.text(row["weight_display"], font_size="10px", color=COLORS["text_muted"]),
                    width="100%", spacing="2",
                )),
                width="100%", spacing="1",
            ),
            rx.cond(
                State.selected_audit_has_optimization,
                    rx.hstack(
                    rx.text("Optimization quality: ", State.selected_audit_optimization_quality_display,
                            font_size="11px", color=COLORS["text_secondary"]),
                    width="100%",
                ),
                rx.box(),
            ),
            rx.heading("AI analysis summary", size="3", color=COLORS["text_primary"]),
            rx.markdown(State.selected_audit["ai_summary"],
                        color=COLORS["text_secondary"], font_size="12px"),
            rx.heading("Findings", size="3", color=COLORS["text_primary"]),
            rx.cond(
                State.has_selected_audit_issues,
                rx.vstack(rx.foreach(State.selected_audit_issues, audit_issue_row),
                          width="100%", spacing="0", align="start"),
                rx.text("No findings were recorded.", color=COLORS["text_muted"], font_size="12px"),
            ),
            rx.heading("Code snapshot", size="3", color=COLORS["text_primary"]),
            rx.box(
                rx.text(State.selected_audit["code_snapshot"], font_family="monospace",
                        font_size="11px", white_space="pre", color=COLORS["text_secondary"]),
                width="100%", max_height="280px", overflow="auto", padding="10px",
                background=COLORS["bg_primary"], border=f"1px solid {COLORS['border']}",
                border_radius="6px",
            ),
            rx.cond(
                State.selected_audit_has_optimization,
                rx.vstack(
                    rx.heading("Generated optimization", size="3", color=COLORS["text_primary"]),
                    rx.text(State.selected_audit_optimization_summary,
                            font_size="12px", color=COLORS["text_secondary"]),
                    rx.box(
                        rx.text(State.selected_audit_optimized_code,
                                font_family="monospace", font_size="11px", white_space="pre",
                                color=COLORS["text_secondary"]),
                        width="100%", max_height="280px", overflow="auto", padding="10px",
                        background=COLORS["bg_primary"], border=f"1px solid {COLORS['border']}",
                        border_radius="6px",
                    ),
                    width="100%", align="start",
                ),
                rx.box(),
            ),
            width="100%", align="start", spacing="3", padding="16px",
            background=COLORS["bg_secondary"], border=f"1px solid {COLORS['border']}",
            border_radius="8px",
        ),
        rx.box(),
    )


def history() -> rx.Component:
    return rx.box(
        navbar(),
        notification_toast(),
        rx.box(
            rx.vstack(
                # Page header
                rx.hstack(
                    rx.vstack(
                        rx.heading("History",
                                   size="7", color=COLORS["text_primary"],
                                   font_weight="700"),
                        rx.text("Your saved code snippets and past analyses.",
                                font_size="14px", color=COLORS["text_secondary"]),
                        spacing="1",
                        align="start",
                    ),
                    rx.spacer(),
                    rx.button(
                        rx.icon("refresh_cw", size=15),
                        "Refresh",
                        on_click=State.load_history,
                        loading=State.is_loading_history,
                        variant="outline",
                        color=COLORS["text_secondary"],
                        border_color=COLORS["border"],
                        size="2",
                    ),
                    align="center",
                    width="100%",
                    padding_bottom="24px",
                ),

                rx.separator(color=COLORS["border"]),

                rx.cond(
                    State.is_loading_history,
                    rx.center(
                        rx.vstack(
                            rx.spinner(size="3", color=COLORS["accent_blue"]),
                            rx.text("Loading audit history...", font_size="13px",
                                    color=COLORS["text_muted"]),
                            spacing="3",
                        ),
                        padding_top="40px",
                    ),
                    rx.vstack(
                        rx.cond(
                            State.history_load_error != "",
                            rx.text(State.history_load_error, color=COLORS["accent_red"],
                                    background="rgba(248,81,73,0.08)", padding="10px",
                                    border_radius="6px", width="100%"),
                            rx.box(),
                        ),
                        rx.heading("Code Audits", size="4", color=COLORS["text_primary"]),
                        rx.cond(
                            State.has_audit_history,
                            rx.grid(
                                rx.foreach(State.audit_history, audit_card),
                                columns=rx.breakpoints({"0px": "1", "720px": "2", "1024px": "3"}),
                                spacing="3", width="100%",
                            ),
                            rx.text("Completed audits will be saved here automatically.",
                                    font_size="13px", color=COLORS["text_muted"]),
                        ),
                        audit_detail(),
                        rx.separator(color=COLORS["border"], width="100%", margin_y="8px"),
                        rx.heading("Saved Snippets", size="4", color=COLORS["text_primary"]),
                        rx.cond(
                            State.has_saved_snippets,
                            rx.grid(
                                rx.foreach(State.history, snippet_card),
                                columns=rx.breakpoints({"0px": "1", "720px": "2", "1024px": "3"}),
                                spacing="4", width="100%",
                            ),
                            empty_history(),
                        ),
                        spacing="4", width="100%", align="start",
                    ),
                ),

                spacing="0",
                width="100%",
                padding=rx.breakpoints({"0px": "24px 16px", "768px": "32px 48px"}),
                max_width="1200px",
                margin="0 auto",
            ),
            margin_top="56px",
            min_height="calc(100vh - 56px)",
            overflow_y="auto",
        ),
        background=COLORS["bg_primary"],
        min_height="100vh",
        class_name="page-scroll",
    )
