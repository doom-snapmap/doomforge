"""Glory kills and stagger: DOOM Eternal's sync interactions, sync entity, sync animWeb and stagger row as DOOM 2016's.

``plan`` reads a demon's sync data from its Eternal decls (the entityDef's ``syncMelee``, the sync entity, its animWeb,
the interactions with their inheritance resolved) and decides which kills the mod can play; ``stagger`` the stagger
row of the threat table; ``interactions`` the ``syncInteractions`` decls; ``entity`` the sync entity and the demon's
sync block; ``web`` the sync animWeb, the sync model's md6Def and the player clips' event carrier;
``expected`` the test bench's table.  Every rule is keyed on Eternal's data (work/GK/DESIGN.md section 1.1).
"""
