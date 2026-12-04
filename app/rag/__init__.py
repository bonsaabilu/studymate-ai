"""Local Retrieval-Augmented-Generation core.

Everything in this package runs locally on the CPU **except** the final answer
generation step, which uses Gemini (see ``app.services.gemini``).

Pipeline::

    extract -> clean -> chunk -> embed (local) -> store in ChromaDB
            -> retrieve -> generate with Gemini -> answer + citations
"""
