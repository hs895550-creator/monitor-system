from __future__ import annotations


def app_stylesheet() -> str:
    return """
    QWidget { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Helvetica Neue", Arial; font-size: 13px; }
    QMainWindow { background: #F3F4F6; }
    #TopBar { background: #111827; border-bottom: 1px solid #0B1220; }
    #TopBarTitle { color: #FFFFFF; font-size: 16px; font-weight: 600; }
    #TopBarMeta { color: #D1D5DB; }
    #TopBarMeta[ok="true"] { color: #34D399; }
    #TopBarMeta[ok="false"] { color: #F87171; }
    #TopBarButton { background: #2563EB; color: #FFFFFF; border: none; padding: 6px 14px; border-radius: 8px; }
    #TopBarButton:hover { background: #1D4ED8; }
    #TopBarButton:pressed { background: #1E40AF; }
    #TopBarButton:disabled { background: #374151; color: #9CA3AF; }

    #Nav { background: #0B1220; border-right: 1px solid #0F172A; }
    #Nav QListWidget { background: transparent; border: none; color: #D1D5DB; }
    #Nav QListWidget::item { padding: 10px 12px; border-radius: 10px; margin: 4px 8px; }
    #Nav QListWidget::item:selected { background: #111827; color: #FFFFFF; }
    #Nav QListWidget::item:hover { background: #0F172A; color: #FFFFFF; }

    #Page { background: transparent; }
    #Panel { background: #FFFFFF; border: 1px solid #E5E7EB; border-radius: 8px; }
    #PanelTitle { font-size: 14px; font-weight: 600; color: #111827; }
    #Hint { color: #6B7280; }
    #Error { color: #B91C1C; }

    #StatCard { background: #FFFFFF; border: 1px solid #E5E7EB; border-radius: 8px; }
    #StatCardTitle { color: #6B7280; }
    #StatCardValue { color: #111827; font-size: 20px; font-weight: 700; }
    #StatCardIcon { color: #2563EB; font-size: 18px; }

    QLineEdit { background: #FFFFFF; border: 1px solid #E5E7EB; padding: 8px 10px; border-radius: 8px; }
    QComboBox { background: #FFFFFF; border: 1px solid #E5E7EB; padding: 7px 10px; border-radius: 8px; }
    QPushButton { background: #111827; color: #FFFFFF; border: none; padding: 8px 12px; border-radius: 8px; }
    QPushButton:hover { background: #0F172A; }
    QPushButton:pressed { background: #0B1220; }
    QPushButton:disabled { background: #9CA3AF; color: #F9FAFB; }

    QTableView { background: #FFFFFF; border: 1px solid #E5E7EB; border-radius: 8px; gridline-color: #F3F4F6; alternate-background-color: #FAFAFB; }
    QHeaderView::section { background: #F9FAFB; color: #111827; padding: 10px 10px; border: none; border-bottom: 1px solid #E5E7EB; font-weight: 700; }
    QTableView::item { padding: 10px 10px; }
    QTableView::item:selected { background: #DBEAFE; color: #111827; }
    QTableView::item:hover { background: #EEF2FF; color: #111827; }
    """
