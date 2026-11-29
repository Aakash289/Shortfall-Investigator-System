# Architecture

The whole process, top to bottom, with each of the 12 investigation stages in its own box. Orange boxes call a Claude model, green boxes are plain code, grey shapes are stored data, and blue shapes are where a person decides. GitHub draws the diagram below; the same diagram is in `docs/architecture.mmd` (open it at mermaid.live to edit) and as a picture in `docs/architecture.png`.

```mermaid
flowchart TB
    %% Shortfall Investigator System: the whole process, top to bottom

    A[("Synthetic data<br/>300 wells, 180 days: production, notes,<br/>work orders, tests, events")]
    B["Morning list<br/>which wells came in short yesterday?"]
    C(["Engineer picks a well"])
    S1["1 Intake<br/>how big is the loss, when did it start,<br/>sudden or gradual?"]
    S2["2 Reality check<br/>is the loss real, or only on paper?"]
    S3["3 Scoping<br/>this well only, or a whole group?"]
    S4["4 Context<br/>gather notes, work orders, events and tests"]
    S5["5 Note reading<br/>turn shift notes into facts<br/>Claude Haiku"]
    S6["6 Candidates<br/>remove causes impossible for this well"]
    S7["7 Evidence<br/>for and against each cause"]
    S8["8 Contradictions<br/>which records cannot both be true?<br/>Claude Sonnet"]
    S9["9 Scoring<br/>keep the strong causes, split the loss"]
    S10["10 Confidence<br/>High, Medium or Low"]
    S11["11 Brief<br/>write it up for the engineer<br/>Claude Sonnet"]
    S12["12 Validation<br/>check the brief against the findings"]
    K(["Engineer approves, corrects or rejects"])
    L[("Saved brief (PDF and Markdown) and trace")]
    M["Evaluation<br/>compare answers with the answer keys"]

    A --> B --> C --> S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8 --> S9 --> S10
    S10 -- "Low: look back 30 days, once" --> S7
    S10 --> S11 --> S12 --> K --> L --> M

    classDef model fill:#FFF4E5,stroke:#B35C00,color:#1B1F24
    classDef code fill:#E8F3F2,stroke:#0E6B66,color:#1B1F24
    classDef store fill:#F1F1EC,stroke:#6B717B,color:#1B1F24
    classDef human fill:#EEF0FB,stroke:#5A6ACF,color:#1B1F24
    class S5,S8,S11 model
    class B,S1,S2,S3,S4,S6,S7,S9,S10,S12,M code
    class A,L store
    class C,K human
```
