from __future__ import annotations

import html

from PyQt5.QtCore import QUrl, Qt, QTimer
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QTextBrowser, QSizePolicy

from ..theme import MESSAGE_CSS


class MarkdownView(QTextBrowser):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.setFrameShape(QTextBrowser.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QTextBrowser { background: transparent; border: 0; padding: 0; }")
        self.setReadOnly(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setMinimumHeight(32)
        self.document().contentsChanged.connect(self._adjust_height)

    def _open_link(self, url: QUrl) -> None:
        if url.scheme() in {"http", "https", "mailto"}:
            QDesktopServices.openUrl(url)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._adjust_height()

    def _adjust_height(self) -> None:
        width = self.viewport().width()
        if width > 20:
            self.document().setTextWidth(width)
        doc_height = int(self.document().size().height()) + 20
        self.setFixedHeight(max(36, doc_height))

    @staticmethod
    def render_markdown(source: str) -> str:
        try:
            import bleach
            import markdown
            from pygments.formatters import HtmlFormatter

            rendered = markdown.markdown(
                source or "",
                extensions=["fenced_code", "tables", "sane_lists", "codehilite"],
                extension_configs={"codehilite": {"guess_lang": False, "noclasses": False}},
                output_format="html5",
            )
            allowed_tags = bleach.sanitizer.ALLOWED_TAGS.union({
                "p", "pre", "code", "div", "span", "h1", "h2", "h3", "h4", "h5", "hr",
                "br", "table", "thead", "tbody", "tr", "th", "td", "ul", "ol", "li", "blockquote",
                "del", "strong", "em", "sup", "sub",
            })
            cleaned = bleach.clean(
                rendered,
                tags=allowed_tags,
                attributes={
                    "a": ["href", "title"], "code": ["class"], "div": ["class"],
                    "span": ["class"], "th": ["align"], "td": ["align"],
                },
                protocols={"http", "https", "mailto"},
                strip=True,
            )
            syntax_css = HtmlFormatter(style="monokai").get_style_defs(".codehilite")
        except Exception:
            cleaned = "<pre>" + html.escape(source or "") + "</pre>"
            syntax_css = ""
        return f"<html><head><style>{MESSAGE_CSS}\n{syntax_css}</style></head><body>{cleaned}</body></html>"

    def set_markdown(self, source: str) -> None:
        self.setHtml(self.render_markdown(source))
        self._adjust_height()
        QTimer.singleShot(0, self._adjust_height)
