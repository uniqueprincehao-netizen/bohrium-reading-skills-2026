# The repair a competent author would apply, expressed as exact string edits.
EDITS = [
    ("n_items", r"n\_items"),                      # unescaped _ in text
    ("\\end{document}", "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}"),  # bib never connected
]
