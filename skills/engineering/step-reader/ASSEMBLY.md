# 3D assembly

The parser gives the assembly's product tree. Each entry under `children` is one use of a component, so a part used twice appears twice.

`placement` is relative to the direct parent, in the file's length unit. For a component inside a subassembly, apply its own placement first, then each parent's in turn up to the top.

For weight, centre of gravity or an assembly sequence, tell the user this skill can't work them out from the file yet, and give no figure or order.
