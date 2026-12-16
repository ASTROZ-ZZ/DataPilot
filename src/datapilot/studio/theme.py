"""Modern SaaS visual design system, Bento Hub components, and Plotly theme for DataPilot."""

import html

import plotly.graph_objects as go
import streamlit as st

COLOR_BLUE = "#4DA3FF"
COLOR_GREEN = "#37C99A"
COLOR_PURPLE = "#8B7CFF"
COLOR_ORANGE = "#FFB84D"
COLOR_CORAL = "#F48FB1"
COLOR_NEGATIVE = "#F27474"
COLOR_TEXT = "#1F2937"
COLOR_MUTED = "#6B7280"
COLOR_BORDER = "#E8EDF3"
COLOR_BG = "#F7F9FC"

FONT_STACK = (
    '"Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", '
    '"Hiragino Sans GB", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif'
)


def _clean_html(markup: str) -> str:
    """Strip line-leading indentation and blank lines so Markdown never renders HTML as <pre><code>."""
    return "\n".join(line.lstrip() for line in markup.splitlines() if line.strip())


def inject_saas_theme() -> None:
    """Inject modern SaaS Dashboard CSS with restrained motion and reduced-motion support."""
    st.markdown(
        """
        <style>
        :root {
            --dp-bg: #F7F9FC;
            --dp-card: #FFFFFF;
            --dp-border: #E8EDF3;
            --dp-text: #1F2937;
            --dp-muted: #6B7280;
            --dp-blue: #4DA3FF;
            --dp-green: #37C99A;
            --dp-green-dark: #159E72;
            --dp-green-soft: #E8FBF3;
            --dp-purple: #8B7CFF;
            --dp-purple-soft: #F1EFFE;
            --dp-orange: #FFB84D;
            --dp-orange-soft: #FFF5E5;
            --dp-blue-soft: #EBF5FF;
            --dp-radius: 16px;
            --dp-shadow: 0 2px 10px rgba(15, 23, 42, 0.035);
            --dp-shadow-hover: 0 8px 24px rgba(15, 23, 42, 0.065);
        }

        /* Global typography & canvas */
        html, body, [class*="css"] {
            font-family: "Inter", -apple-system, BlinkMacSystemFont, "PingFang SC",
                "Hiragino Sans GB", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif !important;
            color: var(--dp-text);
        }
        .stApp {
            background-color: var(--dp-bg) !important;
        }
        .block-container {
            padding-top: 1.75rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1280px !important;
            animation: dpPageFadeIn 0.28s cubic-bezier(0.16, 1, 0.3, 1);
        }

        /* Hide default Streamlit chrome clutter while keeping sidebar toggle */
        header[data-testid="stHeader"] {
            background: rgba(247, 249, 252, 0.82) !important;
            backdrop-filter: blur(8px);
            height: 2.5rem !important;
        }
        #MainMenu, footer { visibility: hidden; }

        /* Left Sidebar SaaS Navigation Shell */
        section[data-testid="stSidebar"] {
            background-color: #FFFFFF !important;
            border-right: 1px solid var(--dp-border) !important;
        }
        section[data-testid="stSidebar"] .block-container {
            padding-top: 1.1rem !important;
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }

        /* Transform sidebar radio into clean SaaS navigation pills */
        section[data-testid="stSidebar"] div[role="radiogroup"] {
            gap: 0.28rem !important;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label {
            background: transparent !important;
            border: 1px solid transparent !important;
            border-radius: 11px !important;
            padding: 0.52rem 0.78rem !important;
            margin: 0 !important;
            width: 100% !important;
            cursor: pointer !important;
            transition: background-color 0.18s ease, border-color 0.18s ease, transform 0.14s ease !important;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
            background: #F3F6FA !important;
        }
        /* Hide raw radio dot circle in sidebar */
        section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {
            display: none !important;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label p {
            font-size: 0.9rem !important;
            font-weight: 500 !important;
            color: #4B5563 !important;
            margin: 0 !important;
        }
        /* Active pill highlight matching reference mint-green sidebar item */
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
            background: var(--dp-green-soft) !important;
            border-color: #C6F4E2 !important;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {
            color: #0F8A61 !important;
            font-weight: 600 !important;
        }

        /* Brand card in sidebar */
        .dp-brand {
            display: flex;
            align-items: center;
            gap: 0.72rem;
            padding: 0.35rem 0.35rem 0.95rem 0.35rem;
            margin-bottom: 0.55rem;
            border-bottom: 1px solid var(--dp-border);
        }
        .dp-brand-logo {
            width: 36px;
            height: 36px;
            border-radius: 11px;
            background: linear-gradient(135deg, #37C99A 0%, #24B386 100%);
            display: flex;
            align-items: center;
            justify-content: center;
            color: #FFFFFF;
            font-weight: 800;
            font-size: 1.05rem;
            box-shadow: 0 4px 10px rgba(55, 201, 154, 0.28);
            flex-shrink: 0;
        }
        .dp-brand-title {
            font-size: 1.04rem;
            font-weight: 700;
            color: var(--dp-text);
            line-height: 1.2;
            letter-spacing: -0.01em;
        }
        .dp-brand-sub {
            font-size: 0.74rem;
            color: var(--dp-muted);
            margin-top: 2px;
        }

        .dp-sidebar-footer {
            margin-top: 0.85rem;
            padding: 0.75rem 0.85rem;
            background: #F8FAFC;
            border: 1px solid var(--dp-border);
            border-radius: 12px;
            font-size: 0.78rem;
            color: var(--dp-muted);
            line-height: 1.55;
        }

        /* Top workspace bar */
        .dp-topbar {
            background: var(--dp-card);
            border: 1px solid var(--dp-border);
            border-radius: var(--dp-radius);
            padding: 1rem 1.35rem;
            margin-bottom: 1.15rem;
            box-shadow: var(--dp-shadow);
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.75rem;
            animation: dpCardIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
        }
        .dp-topbar-left h1 {
            font-size: 1.32rem !important;
            font-weight: 700 !important;
            color: var(--dp-text) !important;
            margin: 0 !important;
            padding: 0 !important;
            letter-spacing: -0.015em;
        }
        .dp-topbar-left p {
            font-size: 0.84rem;
            color: var(--dp-muted);
            margin: 0.2rem 0 0 0;
        }
        .dp-topbar-pills {
            display: flex;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }

        /* Pills & Badges */
        .dp-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.28rem 0.72rem;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 600;
            line-height: 1.2;
            white-space: nowrap;
        }
        .dp-pill-green { background: var(--dp-green-soft); color: #129167; }
        .dp-pill-blue { background: var(--dp-blue-soft); color: #1C72D4; }
        .dp-pill-purple { background: var(--dp-purple-soft); color: #6353E5; }
        .dp-pill-orange { background: var(--dp-orange-soft); color: #C47A12; }
        .dp-pill-neutral { background: #F1F5F9; color: #475569; border: 1px solid #E2E8F0; }

        /* Legacy badge compatibility */
        .dp-badge {
            display: inline-block;
            padding: 0.2rem 0.65rem;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 600;
            margin-right: 0.4rem;
        }
        .dp-badge-teal { background: var(--dp-green-soft); color: #129167; }
        .dp-badge-blue { background: var(--dp-blue-soft); color: #1C72D4; }
        .dp-badge-amber { background: var(--dp-orange-soft); color: #C47A12; }
        .dp-badge-purple { background: var(--dp-purple-soft); color: #6353E5; }

        /* SaaS White Cards */
        .dp-card, .dp-bento-card {
            background: var(--dp-card);
            border: 1px solid var(--dp-border);
            border-radius: var(--dp-radius);
            padding: 1.15rem 1.25rem;
            box-shadow: var(--dp-shadow);
            transition: box-shadow 0.22s ease, transform 0.22s ease, border-color 0.22s ease;
            animation: dpCardIn 0.34s cubic-bezier(0.16, 1, 0.3, 1) both;
        }
        .dp-bento-card:hover {
            box-shadow: var(--dp-shadow-hover);
            border-color: #DCE4EE;
            transform: translateY(-1px);
        }
        .dp-hero {
            background: var(--dp-card);
            border: 1px solid var(--dp-border);
            border-radius: var(--dp-radius);
            padding: 1.1rem 1.3rem;
            margin-bottom: 1rem;
            box-shadow: var(--dp-shadow);
            position: relative;
            overflow: hidden;
        }
        .dp-hero::before {
            content: "";
            position: absolute;
            top: 0; left: 0; bottom: 0;
            width: 4px;
            background: linear-gradient(180deg, #37C99A 0%, #4DA3FF 100%);
        }
        .dp-hero h4 {
            margin: 0 0 0.3rem 0;
            color: var(--dp-text);
            font-size: 1.02rem;
            font-weight: 700;
        }
        .dp-hero p {
            margin: 0;
            color: var(--dp-muted);
            font-size: 0.87rem;
            line-height: 1.55;
        }

        /* Hub Bento Grid matching reference image */
        .dp-bento-grid {
            display: grid;
            grid-template-columns: 1.05fr 1.1fr 0.95fr;
            gap: 1rem;
            margin-bottom: 1.15rem;
        }
        @media (max-width: 1024px) {
            .dp-bento-grid { grid-template-columns: 1fr; }
        }
        .dp-bento-stack {
            display: flex;
            flex-direction: column;
            gap: 1rem;
        }
        .dp-card-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 0.75rem;
        }
        .dp-card-title {
            font-size: 0.94rem;
            font-weight: 650;
            color: var(--dp-text);
        }
        .dp-card-dots {
            width: 26px;
            height: 26px;
            border-radius: 8px;
            border: 1px solid var(--dp-border);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            color: #9CA3AF;
            font-size: 0.8rem;
            background: #FAFCFF;
        }

        /* Segmented bar card (like Conversations limit) */
        .dp-seg-bar {
            display: flex;
            gap: 5px;
            height: 14px;
            width: 100%;
            margin: 0.65rem 0 0.75rem 0;
        }
        .dp-seg-part {
            height: 100%;
            border-radius: 5px;
            transition: flex 0.55s cubic-bezier(0.22, 1, 0.36, 1);
        }
        .dp-legend-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.9rem;
            font-size: 0.78rem;
            color: var(--dp-muted);
        }
        .dp-legend-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 50%;
            margin-right: 5px;
        }

        /* Ring progress card (like Transferred to operator 55%) */
        .dp-ring-wrap {
            display: flex;
            align-items: center;
            gap: 1rem;
        }
        .dp-checklist {
            display: flex;
            flex-direction: column;
            gap: 0.38rem;
            font-size: 0.8rem;
            color: #4B5563;
        }
        .dp-check-item {
            display: flex;
            align-items: center;
            gap: 0.45rem;
        }
        .dp-check-num {
            width: 18px;
            height: 18px;
            border-radius: 50%;
            font-size: 0.68rem;
            font-weight: 700;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
        }
        .dp-check-done { background: var(--dp-green-soft); color: #129167; }
        .dp-check-todo { background: #EEF2F6; color: #64748B; }

        /* Activity feed card (like Answered Chatbot) */
        .dp-feed-list {
            display: flex;
            flex-direction: column;
            gap: 0.68rem;
        }
        .dp-feed-item {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.65rem;
            padding: 0.48rem 0.55rem;
            border-radius: 10px;
            transition: background-color 0.16s ease;
        }
        .dp-feed-item:hover { background: #F8FAFC; }
        .dp-feed-left {
            display: flex;
            align-items: center;
            gap: 0.65rem;
            min-width: 0;
        }
        .dp-avatar {
            width: 34px;
            height: 34px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 0.85rem;
            font-weight: 700;
            flex-shrink: 0;
        }
        .dp-feed-name {
            font-size: 0.85rem;
            font-weight: 600;
            color: var(--dp-text);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .dp-feed-sub {
            font-size: 0.75rem;
            color: var(--dp-muted);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        /* Gauge stat rows (like Time Saved right card) */
        .dp-stat-rows {
            display: flex;
            flex-direction: column;
            gap: 0.55rem;
            margin-top: 0.55rem;
        }
        .dp-stat-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            font-size: 0.8rem;
            color: #4B5563;
        }
        .dp-stat-bar {
            display: inline-block;
            width: 4px;
            height: 14px;
            border-radius: 99px;
            margin-right: 0.5rem;
            vertical-align: middle;
        }
        .dp-stat-val {
            font-weight: 650;
            color: var(--dp-text);
            font-variant-numeric: tabular-nums;
        }

        /* Animated Quick Start Progress Track */
        .dp-flow-card {
            background: var(--dp-card);
            border: 1px solid var(--dp-border);
            border-radius: var(--dp-radius);
            padding: 1rem 1.25rem;
            margin-bottom: 1.15rem;
            box-shadow: var(--dp-shadow);
        }
        .dp-progress-track {
            width: 100%;
            height: 7px;
            background: #EEF2F7;
            border-radius: 999px;
            overflow: hidden;
            margin: 0.55rem 0 0.85rem 0;
        }
        .dp-progress-fill {
            height: 100%;
            border-radius: 999px;
            background: linear-gradient(90deg, #37C99A 0%, #4DA3FF 60%, #8B7CFF 100%);
            transition: width 0.5s cubic-bezier(0.22, 1, 0.36, 1);
        }
        .dp-step-bar {
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
        }
        .dp-step {
            padding: 0.32rem 0.72rem;
            border-radius: 999px;
            font-size: 0.79rem;
            border: 1px solid #E2E8F0;
            background: #F8FAFC;
            color: #64748B;
            transition: all 0.2s ease;
        }
        .dp-step-done {
            border-color: #B6F0DA;
            background: var(--dp-green-soft);
            color: #118D64;
            font-weight: 600;
        }
        .dp-step-active {
            border-color: #BAE0FF;
            background: var(--dp-blue-soft);
            color: #1A6FD1;
            font-weight: 600;
        }

        /* Streamlit Native Widget Upgrades (KPI cards, Forms, Containers, Buttons, Tabs) */
        div[data-testid="stMetric"] {
            background: var(--dp-card) !important;
            border: 1px solid var(--dp-border) !important;
            border-radius: 14px !important;
            padding: 0.95rem 1.1rem !important;
            box-shadow: var(--dp-shadow) !important;
            position: relative;
            overflow: hidden;
            transition: transform 0.18s ease, box-shadow 0.18s ease;
            animation: dpCardIn 0.32s cubic-bezier(0.16, 1, 0.3, 1) both;
        }
        div[data-testid="stMetric"]::before {
            content: "";
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 3px;
            background: linear-gradient(90deg, #4DA3FF 0%, #37C99A 50%, #8B7CFF 100%);
        }
        div[data-testid="stMetric"]:hover {
            transform: translateY(-1px);
            box-shadow: var(--dp-shadow-hover) !important;
        }
        div[data-testid="stMetricLabel"] p {
            color: var(--dp-muted) !important;
            font-size: 0.82rem !important;
            font-weight: 550 !important;
        }
        div[data-testid="stMetricValue"] {
            color: var(--dp-text) !important;
            font-weight: 700 !important;
            font-size: 1.24rem !important;
            line-height: 1.3 !important;
            font-variant-numeric: tabular-nums !important;
            letter-spacing: -0.02em;
            white-space: normal !important;
            overflow-wrap: anywhere !important;
            text-overflow: clip !important;
        }
        div[data-testid="stMetricValue"] > div {
            white-space: normal !important;
            overflow: visible !important;
            text-overflow: clip !important;
        }

        div[data-testid="stForm"],
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--dp-card) !important;
            border: 1px solid var(--dp-border) !important;
            border-radius: var(--dp-radius) !important;
            box-shadow: var(--dp-shadow) !important;
        }

        div[data-testid="stExpander"] {
            background: var(--dp-card) !important;
            border: 1px solid var(--dp-border) !important;
            border-radius: 13px !important;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.02) !important;
            overflow: hidden;
        }

        /* Buttons: clean SaaS pills/rounded rectangles with tactile feedback */
        .stButton > button,
        .stDownloadButton > button,
        .stFormSubmitButton > button {
            border-radius: 10px !important;
            font-weight: 600 !important;
            font-size: 0.86rem !important;
            padding: 0.46rem 1rem !important;
            transition: all 0.18s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }
        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"] {
            background: linear-gradient(135deg, #37C99A 0%, #22B083 100%) !important;
            border: none !important;
            color: #FFFFFF !important;
            box-shadow: 0 3px 10px rgba(55, 201, 154, 0.24) !important;
        }
        .stButton > button[kind="primary"]:hover,
        .stFormSubmitButton > button[kind="primary"]:hover {
            transform: translateY(-1px) !important;
            box-shadow: 0 6px 16px rgba(55, 201, 154, 0.34) !important;
            filter: brightness(1.02);
        }
        .stButton > button[kind="secondary"],
        .stDownloadButton > button {
            background: #FFFFFF !important;
            border: 1px solid #DCE3EC !important;
            color: var(--dp-text) !important;
        }
        .stButton > button[kind="secondary"]:hover,
        .stDownloadButton > button:hover {
            background: #F8FAFC !important;
            border-color: #B9C7D8 !important;
            transform: translateY(-1px) !important;
        }
        .stButton > button:active,
        .stDownloadButton > button:active,
        .stFormSubmitButton > button:active {
            transform: translateY(0) scale(0.985) !important;
        }

        /* Tabs styling */
        div[data-baseweb="tab-list"] {
            background: #FFFFFF !important;
            padding: 0.3rem 0.45rem !important;
            border-radius: 12px !important;
            border: 1px solid var(--dp-border) !important;
            gap: 0.35rem !important;
            margin-bottom: 0.75rem !important;
        }
        button[data-baseweb="tab"] {
            border-radius: 9px !important;
            padding: 0.42rem 0.9rem !important;
            font-weight: 600 !important;
            font-size: 0.85rem !important;
        }
        button[data-baseweb="tab"][aria-selected="true"] {
            background: var(--dp-green-soft) !important;
            color: #118D64 !important;
        }

        /* Plotly chart card wrapper */
        div[data-testid="stPlotlyChart"] {
            background: #FFFFFF !important;
            border: 1px solid var(--dp-border) !important;
            border-radius: 14px !important;
            padding: 0.45rem 0.6rem !important;
            box-shadow: var(--dp-shadow) !important;
            animation: dpCardIn 0.36s cubic-bezier(0.16, 1, 0.3, 1) both;
        }

        /* Alerts & Status Spinner / Skeleton feel */
        div[data-testid="stAlert"] {
            border-radius: 12px !important;
            border: 1px solid var(--dp-border) !important;
            animation: dpPageFadeIn 0.22s ease;
        }
        div[data-testid="stSpinner"] {
            background: linear-gradient(90deg, #FFFFFF 25%, #F0FDF8 50%, #FFFFFF 75%);
            background-size: 200% 100%;
            animation: dpSkeletonPulse 1.6s ease-in-out infinite;
            border: 1px solid #C6F4E2;
            border-radius: 12px;
            padding: 0.75rem 1rem;
        }

        @keyframes dpPageFadeIn {
            from { opacity: 0; transform: translateY(5px); }
            to { opacity: 1; transform: translateY(0); }
        }
        @keyframes dpCardIn {
            from { opacity: 0; transform: translateY(8px); }
            to { opacity: 1; transform: translateY(0); }
        }
        @keyframes dpSkeletonPulse {
            0% { background-position: 200% 0; }
            100% { background-position: -200% 0; }
        }

        /* Respect reduced motion accessibility preference */
        @media (prefers-reduced-motion: reduce) {
            *, *::before, *::after {
                animation-duration: 0.01ms !important;
                animation-iteration-count: 1 !important;
                transition-duration: 0.01ms !important;
                scroll-behavior: auto !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def apply_saas_chart_layout(
    fig: go.Figure, *, height: int = 310, show_legend: bool | None = None
) -> go.Figure:
    """Apply clean SaaS Dashboard aesthetics to Plotly charts."""
    layout_kwargs: dict[str, object] = {
        "height": height,
        "paper_bgcolor": "#FFFFFF",
        "plot_bgcolor": "#FFFFFF",
        "barcornerradius": 6,
        "margin": {"l": 16, "r": 16, "t": 22, "b": 24},
        "font": {"family": FONT_STACK, "color": COLOR_TEXT, "size": 12},
        "xaxis": {
            "showgrid": False,
            "zeroline": False,
            "linecolor": COLOR_BORDER,
            "tickfont": {"color": COLOR_MUTED, "size": 11},
        },
        "yaxis": {
            "showgrid": True,
            "gridcolor": "#EEF2F7",
            "griddash": "dot",
            "zeroline": False,
            "tickfont": {"color": COLOR_MUTED, "size": 11},
        },
        "hoverlabel": {
            "bgcolor": "#111827",
            "bordercolor": "#111827",
            "font": {"family": FONT_STACK, "color": "#F9FAFB", "size": 12},
        },
    }
    if show_legend is not None:
        layout_kwargs["showlegend"] = show_legend
        if show_legend:
            layout_kwargs["legend"] = {
                "orientation": "h",
                "yanchor": "bottom",
                "y": 1.02,
                "xanchor": "right",
                "x": 1.0,
                "font": {"size": 11, "color": COLOR_MUTED},
            }
    fig.update_layout(**layout_kwargs)
    return fig


def render_sidebar_brand(model_status, custom_count: int, board_count: int) -> None:
    st.sidebar.markdown(
        _clean_html(
            """
            <div class="dp-brand">
                <div class="dp-brand-logo">✦</div>
                <div>
                    <div class="dp-brand-title">DataPilot</div>
                    <div class="dp-brand-sub">AI Business Analytics</div>
                </div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )


def render_sidebar_footer(model_status, custom_count: int, board_count: int) -> None:
    mode_tag = (
        f'<span class="dp-pill dp-pill-green">● {html.escape(str(model_status.provider))}</span>'
        if model_status.configured
        else '<span class="dp-pill dp-pill-blue">● 本地确定性引擎</span>'
    )
    st.sidebar.markdown(
        _clean_html(
            f"""
            <div class="dp-sidebar-footer">
                <div style="margin-bottom:0.4rem;">{mode_tag}</div>
                <div>自有数据集：<strong>{custom_count}</strong> 个 · 已存看板：<strong>{board_count}</strong> 个</div>
                <div style="margin-top:0.2rem;font-size:0.73rem;color:#94A3B8;">🔒 DuckDB 受控只读 · 零未授权外发</div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )


def render_topbar(
    title: str,
    subtitle: str,
    *,
    model_status=None,
    active_source_label: str | None = None,
    extra_pill: tuple[str, str] | None = None,
) -> None:
    pills: list[str] = []
    if active_source_label:
        pills.append(
            f'<span class="dp-pill dp-pill-purple">📊 {html.escape(active_source_label)}</span>'
        )
    if model_status is not None:
        if model_status.configured:
            pills.append(
                f'<span class="dp-pill dp-pill-green">● API: {html.escape(str(model_status.model))}</span>'
            )
        else:
            pills.append('<span class="dp-pill dp-pill-blue">● 本地确定性分析</span>')
    if extra_pill is not None:
        cls, txt = extra_pill
        pills.append(f'<span class="dp-pill {cls}">{html.escape(txt)}</span>')

    st.markdown(
        _clean_html(
            f"""
            <div class="dp-topbar">
                <div class="dp-topbar-left">
                    <h1>{html.escape(title)}</h1>
                    <p>{html.escape(subtitle)}</p>
                </div>
                <div class="dp-topbar-pills">{"".join(pills)}</div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )


def render_hub_bento(
    *,
    model_status,
    builtin_sources: dict[str, str],
    custom_sources: dict[str, str],
    metric_counts: dict[str, int],
    board_count: int,
    export_count: int,
) -> None:
    """Render the reference-inspired 3-column SaaS Bento Overview Grid on the Hub page."""
    total_sources = len(builtin_sources) + len(custom_sources)
    total_custom_metrics = sum(metric_counts.values())
    seg_a = max(1, len(custom_sources) + len(builtin_sources))
    seg_b = max(
        1, total_custom_metrics + 9
    )  # includes 9 built-in gold semantic metrics
    seg_c = max(1, board_count + 1)

    # Calculate real onboarding readiness percentage (4 milestones)
    m1_done = True  # Local deterministic or API configured is always ready
    m2_done = len(custom_sources) > 0
    m3_done = total_custom_metrics > 0
    m4_done = board_count > 0 or export_count > 0
    done_steps = sum((m1_done, m2_done, m3_done, m4_done))
    pct = int(round(100 * done_steps / 4))
    circumference = 150.8  # 2 * pi * 24
    dash_offset = round(circumference * (1 - pct / 100), 1)

    def step_item(num: int, text: str, done: bool) -> str:
        cls = "dp-check-num dp-check-done" if done else "dp-check-num dp-check-todo"
        mark = "✓" if done else str(num)
        return (
            f'<div class="dp-check-item">'
            f'<span class="{cls}">{mark}</span>'
            f"<span>{html.escape(text)}</span></div>"
        )

    # Middle column: feed items from actual custom + built-in datasets
    feed_rows: list[str] = []
    avatar_styles = [
        ("#E8FBF3", "#129167", "📊"),
        ("#F1EFFE", "#6353E5", "🧭"),
        ("#EBF5FF", "#1C72D4", "🛍️"),
        ("#FFF5E5", "#C47A12", "🚕"),
    ]
    combined_items: list[tuple[str, str, str, str, str]] = []
    for sid, lbl in list(custom_sources.items())[:3]:
        mc = metric_counts.get(sid, 0)
        combined_items.append(
            (
                lbl,
                f"自有数据源 ({sid}) · {mc} 项已发布指标",
                "Active" if mc > 0 else "Draft",
                "dp-pill-green" if mc > 0 else "dp-pill-orange",
                "自有",
            )
        )
    for sid, lbl in builtin_sources.items():
        if len(combined_items) >= 4:
            break
        m_info = (
            "6 项零售核心指标"
            if sid == "retail_gold"
            else ("3 项出行收入指标" if sid == "rides_gold" else "10 万行公开样本")
        )
        combined_items.append(
            (lbl, f"内置基线 ({sid}) · {m_info}", "Ready", "dp-pill-blue", "内置")
        )

    for idx, (name, sub, badge, pill_cls, _) in enumerate(combined_items):
        bg, fg, icon = avatar_styles[idx % len(avatar_styles)]
        feed_rows.append(
            f'<div class="dp-feed-item">'
            f'<div class="dp-feed-left">'
            f'<div class="dp-avatar" style="background:{bg};color:{fg};">{icon}</div>'
            f'<div style="min-width:0;">'
            f'<div class="dp-feed-name">{html.escape(name)}</div>'
            f'<div class="dp-feed-sub">{html.escape(sub)}</div>'
            f"</div></div>"
            f'<span class="dp-pill {pill_cls}">{badge}</span>'
            f"</div>"
        )

    api_status_text = (
        f"{model_status.provider} ({model_status.model})"
        if model_status.configured
        else "本地确定性模式"
    )
    key_mask_text = (
        "已安全保存 (0600)"
        if model_status.workspace_saved
        else ("环境变量已加载" if model_status.env_available else "免密钥离线就绪")
    )

    st.markdown(
        _clean_html(
            f"""
            <div class="dp-bento-grid">
                <div class="dp-bento-stack">
                    <div class="dp-bento-card">
                        <div class="dp-card-head">
                            <span class="dp-card-title">语义资产与看板容量</span>
                            <span class="dp-card-dots">•••</span>
                        </div>
                        <div style="font-size:0.81rem;color:#6B7280;">
                            当前已就绪 <strong>{total_sources}</strong> 个数据源与 <strong>{total_custom_metrics + 9}</strong> 项受控指标
                        </div>
                        <div class="dp-seg-bar">
                            <div class="dp-seg-part" style="flex:{seg_a};background:#37C99A;"></div>
                            <div class="dp-seg-part" style="flex:{seg_b};background:#8B7CFF;"></div>
                            <div class="dp-seg-part" style="flex:{seg_c};background:#4DA3FF;"></div>
                        </div>
                        <div class="dp-legend-row">
                            <span><i class="dp-legend-dot" style="background:#37C99A;"></i>数据源 ({total_sources})</span>
                            <span><i class="dp-legend-dot" style="background:#8B7CFF;"></i>语义指标 ({total_custom_metrics + 9})</span>
                            <span><i class="dp-legend-dot" style="background:#4DA3FF;"></i>BI 看板 ({board_count})</span>
                        </div>
                    </div>
                    <div class="dp-bento-card">
                        <div class="dp-card-head">
                            <span class="dp-card-title">新用户产品主线进度</span>
                            <span class="dp-pill dp-pill-green">{done_steps}/4 已就绪</span>
                        </div>
                        <div class="dp-ring-wrap">
                            <svg width="64" height="64" viewBox="0 0 60 60" style="flex-shrink:0;">
                                <circle cx="30" cy="30" r="24" fill="none" stroke="#EEF2F6" stroke-width="5.5"/>
                                <circle cx="30" cy="30" r="24" fill="none" stroke="#37C99A" stroke-width="5.5"
                                    stroke-linecap="round"
                                    stroke-dasharray="{circumference}"
                                    stroke-dashoffset="{dash_offset}"
                                    transform="rotate(-90 30 30)"/>
                                <text x="30" y="34" text-anchor="middle" font-size="12.5" font-weight="700" fill="#1F2937">{pct}%</text>
                            </svg>
                            <div class="dp-checklist">
                                {step_item(1, "配置 API 或启用本地模式", m1_done)}
                                {step_item(2, "上传 CSV 并完成质量检查", m2_done)}
                                {step_item(3, "推荐、确认并发布业务指标", m3_done)}
                                {step_item(4, "生成 BI 看板与导出策略报告", m4_done)}
                            </div>
                        </div>
                    </div>
                </div>
                <div class="dp-bento-card">
                    <div class="dp-card-head">
                        <span class="dp-card-title">活跃数据源与语义目录</span>
                        <span class="dp-pill dp-pill-neutral">实时工作区</span>
                    </div>
                    <div class="dp-feed-list">
                        {"".join(feed_rows)}
                    </div>
                </div>
                <div class="dp-bento-card">
                    <div class="dp-card-head">
                        <span class="dp-card-title">受控引擎与安全态势</span>
                        <span class="dp-card-dots">•••</span>
                    </div>
                    <div style="display:flex;flex-direction:column;align-items:center;margin:0.2rem 0 0.45rem 0;">
                        <svg width="156" height="88" viewBox="0 0 160 90">
                            <path d="M 18 78 A 62 62 0 0 1 60 20" fill="none" stroke="#8B7CFF" stroke-width="11" stroke-linecap="round"/>
                            <path d="M 65 18 A 62 62 0 0 1 112 25" fill="none" stroke="#4DA3FF" stroke-width="11" stroke-linecap="round"/>
                            <path d="M 117 28 A 62 62 0 0 1 142 78" fill="none" stroke="#FFB84D" stroke-width="11" stroke-linecap="round"/>
                            <text x="80" y="62" text-anchor="middle" font-size="22" font-weight="800" fill="#1F2937">100%</text>
                            <text x="80" y="79" text-anchor="middle" font-size="10.5" fill="#6B7280">SQL 只读证据复核</text>
                        </svg>
                    </div>
                    <div class="dp-stat-rows">
                        <div class="dp-stat-row">
                            <span><i class="dp-stat-bar" style="background:#8B7CFF;"></i>分析模式</span>
                            <span class="dp-stat-val">{html.escape(api_status_text)}</span>
                        </div>
                        <div class="dp-stat-row">
                            <span><i class="dp-stat-bar" style="background:#4DA3FF;"></i>凭据状态</span>
                            <span class="dp-stat-val">{html.escape(key_mask_text)}</span>
                        </div>
                        <div class="dp-stat-row">
                            <span><i class="dp-stat-bar" style="background:#FFB84D;"></i>已存看板 / 导出</span>
                            <span class="dp-stat-val">{board_count} / {export_count}</span>
                        </div>
                    </div>
                </div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )


def render_quickstart_stepper(stage: int) -> None:
    """Render an animated 5-stage Quick Start progress bar (stage 1..5)."""
    pct_map = {1: 20, 2: 45, 3: 68, 4: 88, 5: 100}
    pct = pct_map.get(stage, 20)
    labels = [
        (1, "① 配置 API"),
        (2, "② 上传 CSV"),
        (3, "③ 字段与质量检查"),
        (4, "④ 推荐与发布指标"),
        (5, "⑤ AI 分析与看板"),
    ]
    pills: list[str] = []
    for idx, text in labels:
        if idx < stage or (stage == 5 and idx == 5):
            cls = "dp-step dp-step-done"
        elif idx == stage:
            cls = "dp-step dp-step-active"
        else:
            cls = "dp-step"
        pills.append(f'<span class="{cls}">{text}</span>')

    st.markdown(
        _clean_html(
            f"""
            <div class="dp-flow-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span style="font-size:0.86rem;font-weight:650;color:#1F2937;">一条龙接入主线进度</span>
                    <span class="dp-pill dp-pill-green">{pct}% 完成</span>
                </div>
                <div class="dp-progress-track">
                    <div class="dp-progress-fill" style="width:{pct}%;"></div>
                </div>
                <div class="dp-step-bar">{"".join(pills)}</div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )
