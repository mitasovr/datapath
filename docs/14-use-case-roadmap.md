# Use-case roadmap

Status: living backlog of product scenarios; ordering and scope are tentative.

## Purpose

This document is the long-term home for user-facing scenarios that Datapath may
support. It describes the user outcome, relevant inputs, end-to-end workflow,
and possible follow-up capabilities without turning every idea into an
implementation commitment.

The technical milestone sequence remains in [04-roadmap.md](./04-roadmap.md).
When a scenario becomes an active delivery target, it should receive a focused
plan with acceptance criteria and link back to an appropriate technical
milestone.

## Scenario lifecycle

Each scenario should move through the following states:

1. **Idea:** the problem and intended outcome are recorded.
2. **Discovery:** target users, available data, legal constraints, and
   willingness to pay are being validated.
3. **Candidate:** the workflow is understood well enough to define a thin
   vertical slice.
4. **Active:** implementation and user testing are in progress.
5. **Validated:** repeated use has demonstrated a meaningful result.
6. **Parked:** work is intentionally paused, with the reason recorded.

Prioritization should consider frequency and severity of the user problem,
access to trustworthy data, time to first useful result, reuse of existing
Datapath capabilities, operational cost, privacy and compliance risk, and
evidence that users will return or pay.

## Active candidate: personal expense analysis from bank statements

**Lifecycle:** Active.

### User outcome

A user uploads a bank statement and receives a checked, normalized transaction
history, a useful financial overview, and grounded observations about personal
spending.

### Inputs

- bank statements in supported document or tabular formats;
- user confirmation when transaction-table selection, column mapping, or
  categorization is uncertain;
- optional statements from additional accounts or periods.

### Core workflow

```text
Bank statement upload
  -> extraction and table detection
  -> transaction mapping and user confirmation when needed
  -> canonical transaction history with source lineage
  -> reconciled financial overview
  -> grounded analysis and relevant next actions
```

The first version should summarize income and expenses, changes over time,
largest transactions, recurring descriptions or counterparties, and category
breakdowns where the source data supports them. Every finding must be traceable
to imported transactions or reproducible aggregates.

### Possible extensions

- recurring payment and subscription detection;
- budget tracking and cash-flow forecasting;
- anomaly or duplicate-payment detection;
- multi-account and multi-currency reconciliation;
- category correction that improves future imports;
- privacy-preserving household views.

### Existing plans

- [Initial go-to-market plan](./12-go-to-market.md)
- [Thin vertical slice — bank statement analysis](./hosted-product-plan/06-thin-vertical-slice.md)
- [Hosted product plan](./13-hosted-product-development-plan.md)

## Idea: local grocery basket comparison and replenishment planning

**Lifecycle:** Idea.

### User outcome

A user learns which of the local stores they already use offers the lowest
total cost for a normal grocery basket. The goal is not to find a different
store for every individual item, but to compare realistic whole-basket totals
and make a practical shopping recommendation.

The scenario remains useful without access to online store catalogs. Receipts
alone provide observed product prices at a specific store and time. A history
of receipts from one store can reveal price changes, while receipts from
multiple stores can compare prices for products that were actually purchased
in more than one place. Online catalogs extend the scenario with current,
broader coverage, but they are not a prerequisite.

With sufficient purchase history, the same scenario can predict what the user
is likely to need soon, identify what may be needed now, and provide grounded
insights or optimization suggestions about purchasing habits.

### Inputs

- the stores and locations the user normally shops at;
- photographed or uploaded receipts processed through the document extraction
  mechanism used for other PDFs and images;
- purchase history imported from online-store accounts or exports;
- optional current online catalogs and prices where stores make them available;
- optional user preferences such as acceptable substitutions, preferred
  brands, pack sizes, dietary constraints, maximum travel distance, and loyalty
  program eligibility.

Store catalog access must respect authentication requirements, rate limits,
robots policies, and applicable terms. When no sufficiently current catalog is
available, the system should use receipt observations and clearly identify
their dates instead of presenting historical prices as current catalog prices.

### Core workflow

```text
Select usual stores and locations
  -> connect purchase history or upload receipts
  -> extract products, quantities, prices, store, and purchase date
  -> normalize and match the same products across purchases
  -> optionally retrieve current catalogs and location-specific prices
  -> construct a normal or user-edited basket
  -> compare observed or current prices and basket totals by store
  -> explain the recommendation, uncertainty, and missing items
```

In receipt-only mode, the system can provide two useful results before it can
recommend a complete current basket:

- for one store, show price history and highlight increases or decreases for
  repeatedly purchased products;
- for multiple stores, compare the latest observed prices for products matched
  across their receipts and summarize which store has historically been less
  expensive for the comparable subset.

The recommendation should favor a practical purchase plan. The default result
is one store with the best comparable total. A split-basket recommendation may
be offered separately only when its savings exceed a user-defined inconvenience
threshold. Receipt-derived comparisons must be labeled as historical when the
prices were observed on different dates or cannot be confirmed as current.

### Product identity and price comparison

Matching must distinguish an exact product from a substitute. Brand, variant,
quantity, unit, pack size, and store location may all affect comparability.
Where an exact match is unavailable, the system should either use an explicitly
allowed substitute or mark the item as unmatched. It should normalize prices to
comparable units while preserving the actual pack count and basket total a user
would pay.

The result should expose:

- total price for each sufficiently complete store basket;
- matched, substituted, missing, and unavailable products;
- price source, observation date, and store location;
- discounts or loyalty prices and their eligibility assumptions;
- confidence in product and receipt matching;
- the expected savings relative to the user's usual option.

### Replenishment and prediction

When enough dated purchase history exists, estimate a replenishment interval
for recurring products and produce two separate views:

- **Buy now:** products likely to be depleted or overdue;
- **Coming soon:** products likely to be needed within a selected time window.

Predictions should include confidence and the evidence used, allow users to
correct false assumptions, and avoid presenting occasional purchases as stable
habits. Household size, seasonality, bulk purchases, travel, and purchases made
outside connected sources are important sources of uncertainty.

### Purchase analysis and possible insights

- changes in total grocery spending and purchase frequency;
- frequently purchased products with cheaper acceptable equivalents;
- pack-size or unit-price inefficiencies;
- products repeatedly bought urgently or in unusually small quantities;
- waste-risk signals inferred from purchases made faster than expected usage;
- concentration of spending by category, store, or brand;
- realistic savings from changing store, basket composition, timing, or loyalty
  program use.

Insights must be supported by visible purchase records, receipt or catalog
prices, and stated assumptions. They should be suggestions rather than claims
about actual consumption or waste that the available data cannot prove.

### Candidate thin vertical slice

Start with receipt uploads and a small set of repeat grocery products. For one
store, extract the store, purchase date, product identity, quantity, and paid
price, then show price changes across receipts. For two or three stores, match
the same products, compare their latest observed prices, and show the dates and
matching confidence. Add current online catalogs later to expand coverage and
support current whole-basket recommendations. Defer replenishment prediction
and behavioral optimization until receipt extraction and product matching are
reliable.

### Open questions

- Which stores expose location-specific, sufficiently current prices in a form
  that can be used reliably and lawfully?
- Can online account history be exported or accessed with user authorization?
- What receipt fields and languages must the first extractor support?
- How old may receipt evidence be before stores should no longer be compared?
- How should products with variable weight, deposits, promotions, and loyalty
  pricing be represented?
- What basket completeness threshold makes store totals comparable?
- What savings justify recommending a second store?
- How will users correct product matches and teach acceptable substitutions?
- Which personal purchase data should remain local, and what may be processed
  by a hosted service with explicit consent?

## Adding future scenarios

Add each new scenario as a section in this document while it is an idea or in
discovery. Include its lifecycle, user outcome, inputs, core workflow, data and
trust constraints, candidate thin vertical slice, and open questions. Split it
into a dedicated planning document only when it becomes an active delivery
target and requires detailed acceptance criteria.
