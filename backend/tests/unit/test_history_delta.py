from app.services.sync_service import HistoryDelta


def rec(**kw):
    return kw


def test_add_then_delete_cancels_out():
    d = HistoryDelta()
    d.absorb(rec(messagesAdded=[{"message": {"id": "a"}}]))
    d.absorb(rec(messagesDeleted=[{"message": {"id": "a"}}]))
    assert d.added == set() and d.deleted == {"a"}


def test_delete_then_readd_keeps_add():
    d = HistoryDelta()
    d.absorb(rec(messagesDeleted=[{"message": {"id": "a"}}]))
    d.absorb(rec(messagesAdded=[{"message": {"id": "a"}}]))
    assert d.added == {"a"} and d.deleted == set()


def test_label_changes_keep_latest_full_label_set_and_drop_on_delete():
    d = HistoryDelta()
    d.absorb(
        rec(labelsRemoved=[{"message": {"id": "b", "labelIds": ["INBOX"]}, "labelIds": ["UNREAD"]}])
    )
    d.absorb(
        rec(
            labelsAdded=[
                {"message": {"id": "b", "labelIds": ["INBOX", "STARRED"]}, "labelIds": ["STARRED"]}
            ]
        )
    )
    assert d.labels == {"b": ["INBOX", "STARRED"]}
    d.absorb(rec(messagesDeleted=[{"message": {"id": "b"}}]))
    assert d.labels == {}
