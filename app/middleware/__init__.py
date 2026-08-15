"""Cross-cutting request handling that is not a route.

Each module here mounts itself through an `install(app)` function so main.py
states the ORDER of the stack in one place, rather than scattering
`add_middleware` calls across the codebase.
"""
