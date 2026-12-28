"""The outage watch: one light probe a second, all the time, with the app closed
(docs/adr/0019).

``detector`` says what is an outage, from the probes alone. ``watcher`` sends them, writes what
happened and tells the person. ``autostart`` keeps it running, by the system's own means.
"""
