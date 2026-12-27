from mounts.doom_eternal.eternal.emit.stages.gore import _replaced_bake


def test_container_selection_for_a_shared_parent_model():
    ctx = dict(selected="variant", active_bake=b"table", ancestors={"parent.md6"}, replaced=set())
    assert _replaced_bake("base", "md6def/parent.md6", "body", b"table", **ctx)
    assert not _replaced_bake("variant", "parent.md6", "body", b"table", **ctx)
    assert not _replaced_bake("other", "parent.md6", "body", b"different", **ctx)
    assert not _replaced_bake("cut", "split.md6", "body", b"table", **ctx)
    ctx["replaced"].add("body")
    assert _replaced_bake("base", "parent.md6", "body", b"different", **ctx)
