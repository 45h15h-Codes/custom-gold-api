"""Price sources. Each module has fetch() -> {metal: Quote}, raising on failure."""

from goldapi.sources import allindiabullion, ibja, navkar, yahoo

SOURCES = {
    allindiabullion.NAME: allindiabullion.fetch,
    navkar.NAME: navkar.fetch,
    ibja.NAME: ibja.fetch,
    yahoo.NAME: yahoo.fetch,
}
