# Mahavir Shree International procurement OpenProject plugin

This gem is the thin OpenProject-facing portion of the procurement system.
It must not define database migrations or save procurement records through
OpenProject models. Procurement persistence is provided by the separately
deployed procurement service and database.

The plugin registers a work-package Procurement tab through OpenProject
17.0.2's `WorkPackageTabsService`. The tab passes read-only work-package and
user context to the separately deployed procurement application.
