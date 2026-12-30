-- One lane, to and fro.
-- From Natro Macro's "Slimline" pattern (https://github.com/NatroTeam/NatroMacro, GPL-3.0).
SetName("Slimline")
SetLength(1)      -- Natro's size: 0.5 is small, 1 medium, 2 very large
SetWidth(1)       -- Natro's width: how many lanes or rounds

local size, reps = Pattern.Length, Pattern.Width
local tile = 4       -- studs in a flower

Walk(Left, (4 * size + reps * 0.1 - 0.1) * tile)
Walk(Right, 8 * size * tile)
Walk(Left, 4 * size * tile)
