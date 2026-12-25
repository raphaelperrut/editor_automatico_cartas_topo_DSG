def classFactory(iface):
    from .plugin import PluginEditor
    return PluginEditor(iface)
