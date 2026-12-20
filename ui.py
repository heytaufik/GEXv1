from html import escape


def level_card_html(
    label: str,
    mapped_value: float | None,
    source_value: float | None,
    accent: str,
) -> str:
    safe_label = escape(label)
    safe_accent = escape(accent)
    if mapped_value is None:
        display_value = "Unavailable"
        source_text = "Current NQ quote or source level needed"
        marker = ""
    else:
        display_value = f"{mapped_value:,.2f}"
        source_text = (
            f"QQQ source: {source_value:,.2f}"
            if source_value is not None
            else "QQQ source unavailable"
        )
        marker = (
            '<circle cx="343" cy="75" r="5" fill="#05090f" '
            f'stroke="{safe_accent}" stroke-width="3"/>'
        )

    html = f"""
    <article class="level-card" style="--level-accent:{safe_accent}">
        <div class="level-card-head">
            <div>
                <div class="level-card-kicker">NQ SCALE</div>
                <h3>{safe_label}</h3>
            </div>
            <span class="level-card-dot"></span>
        </div>
        <div class="level-card-value">{display_value}</div>
        <div class="level-card-source">{escape(source_text)}</div>
        <svg class="level-chart" viewBox="0 0 420 150" role="img"
             aria-label="{safe_label} stylized scale preview">
            <defs>
                <linearGradient id="fill-{safe_accent.lstrip('#')}" x1="0" y1="0"
                                x2="0" y2="1">
                    <stop offset="0%" stop-color="{safe_accent}" stop-opacity=".28"/>
                    <stop offset="100%" stop-color="{safe_accent}" stop-opacity="0"/>
                </linearGradient>
            </defs>
            <g class="chart-grid">
                <line x1="0" y1="30" x2="420" y2="30"/>
                <line x1="0" y1="75" x2="420" y2="75"/>
                <line x1="0" y1="120" x2="420" y2="120"/>
            </g>
            <path class="chart-area"
                  d="M0 116 C45 108 64 92 94 96 S146 118 184 91
                     S244 71 276 82 S322 54 343 75 S386 63 420 45
                     L420 150 L0 150 Z"
                  fill="url(#fill-{safe_accent.lstrip('#')})"/>
            <path class="chart-line"
                  d="M0 116 C45 108 64 92 94 96 S146 118 184 91
                     S244 71 276 82 S322 54 343 75 S386 63 420 45"
                  stroke="{safe_accent}" fill="none"/>
            {marker}
        </svg>
        <div class="level-card-foot">Stylized scale preview · not a price history</div>
    </article>
    """
    return "".join(line.strip() for line in html.splitlines())
