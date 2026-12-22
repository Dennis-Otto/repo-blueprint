### Bug fixes

- **A sequence diagram shows its participants again:** the pictures that `scripts/diagrams.sh` draws of a `sequenceDiagram` showed arrows between nothing, because the white or dark card behind the diagram covered the participants and their lines. The card now lies below everything that Mermaid draws. The pull request of the update draws these pictures anew: its check *diagrams* fails once, and the diagram bot commits them onto its branch. The pictures of every other kind of diagram stay as they are, byte for byte.
