# EHR logos

Drop a vendor logo here named after its connector key and it replaces the
generated monogram everywhere the EHR is shown — picker, connector list,
connector detail.

    app/static/ehr/athena.svg
    app/static/ehr/eclinicalworks.png

Accepted: `.svg` `.png` `.webp` `.jpg`. The key must match `Connection.ehr`
exactly (the folder name under `app/connectors/`), or the file is ignored and
the monogram stays.

Square assets with transparent backgrounds render best; they are drawn into a
36px box with `object-fit: contain`, so nothing is cropped.

Nothing here is required. With no files at all, every EHR gets a monogram in a
colour derived from its key — stable across screens and across restarts.

These are third-party trademarks. Only add files you have the right to use.
