"""The DCC adapter seam (base) and its implementations (blender, …).

core/ and checks/ may import dcc.base — the seam — but never an
implementation, so the task graph never learns a specific DCC.
"""
