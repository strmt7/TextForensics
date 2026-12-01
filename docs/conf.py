"""Sphinx configuration for the TextForensics documentation."""

project = "TextForensics"
extensions = ["myst_parser"]
root_doc = "index"
exclude_patterns = ["_build"]
myst_heading_anchors = 4
html_theme = "sphinx_rtd_theme"
