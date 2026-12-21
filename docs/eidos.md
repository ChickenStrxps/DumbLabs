# Eidos

A catalog handle from Kosmos is the input. Compile a view with
`python eidos.py --db DB view PROJECT explore HANDLE --html`. Omit --html
to obtain a compact versioned interface specification. Width is in CSS pixels.
Supply the HTML to a T3 HTML preview or embed the renderer output in an app.
All data labels are escaped. Native disclosure supports keyboard operation.

Record a user's explicit decision with
`python eidos.py --db DB feedback PROJECT explore interaction "Prefer grouped browsing" --prefer disclosure`.
The choice applies only to that project and intent. Omit --prefer for feedback
that does not request a component. Cortex preserves the correction chain.

## Documentation ownership

Eidos compiles README.md from docs/capabilities.json. Update the subsystem's
entry and linked evidence with its implementation, then run
`python eidos.py readme`. CI checks drift on each push to a research branch
and on pull requests. A human still verifies that each description follows from
its evidence. Research measurements stay in linked reports.

## Research and open hypotheses

Partial specifications can guide view selection while retaining user control
([Voyager 2](https://idl.cs.washington.edu/files/2017-Voyager2-CHI.pdf)).
Eidos uses semantic captions and headers for comparison views
([WAI tables](https://www.w3.org/WAI/tutorials/tables/caption-summary/)).
The viewport threshold and grouping heuristic are hypotheses. Measure task
completion time, factual errors and corrections with users before promotion.
Charts, graphs and timelines need task-specific trials. Real model tokens,
assistive technology usability and user satisfaction remain unmeasured.

## DumbMCP

An embedded DumbMCP host can import eidosProvider from ../eidos_provider.mjs
and pass a map of publication names to compiled views. Include the resulting
provider in createGateway and explicitly grant the client the eidos project.
The read-only eidos.view tool returns the component and immutable catalog
reference. The consuming application needs authorized access to the catalog
to render it. Publication is opt-in per host.

Save the returned JSON and run `python eidos.py --db DB render view.json`
to resolve its catalog and render locally. An application can supply its own
styles for the semantic elements.

The [GOV.UK accordion guidance](https://design-system.service.gov.uk/components/accordion/)
warns that hidden material is easy to miss. Keep attention items visible
outside collapsed groups. Proximity within a classification is a design
hypothesis; test comprehension before making it a learned preference.
[Local measurements](catalog-benchmark.json) cover lookup, render time and
representation size. They exclude model tokenization and user outcomes.

Eidos passes subsystem records and their evidence dependencies through Kosmos
before rendering the capability table. Missing evidence files and duplicate
subsystem IDs fail compilation. Axiom can independently checkpoint the CI rule.
Chimera has no qualified model route for this operation; compilation is deterministic.
Evolution records independently evaluated classification changes in Cortex.
