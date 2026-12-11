# Harness CD Pipeline Top-Level YAML Schema and Variables

## Top-Level Pipeline Structure

A Harness CD pipeline YAML lives under the `pipeline` root key. Every pipeline defines `name`, `identifier`, `projectIdentifier`, `orgIdentifier`, optional `variables`, and an ordered list of `stages`.

```yaml
pipeline:
  name: Deploy Payments API to Staging
  identifier: deploy_payments_api_to_staging
  projectIdentifier: payments_api
  orgIdentifier: default
  description: Converted from Spinnaker pipeline
  variables:
    - name: imageTag
      type: String
      default: latest
      required: true
    - name: namespace
      type: String
      default: staging
      allowedValues: staging, qa
  stages:
    - stage:
        name: Deploy to Staging
        identifier: deploy_to_staging
        type: Deployment
        spec: {}
```

## Parallel Stage Execution Groups

When Spinnaker stages run in parallel (sharing the same `requisiteStageRefIds` wave), Harness wraps them in a `parallel` block inside `stages`:

```yaml
stages:
  - parallel:
      - stage:
          name: Deploy Baseline
          identifier: deploy_baseline
          type: Deployment
          spec: {}
      - stage:
          name: Deploy Canary
          identifier: deploy_canary
          type: Deployment
          spec: {}
  - stage:
      name: Approve Production Rollout
      identifier: approve_production_rollout
      type: Approval
      spec: {}
```

## Pipeline Variables and Expressions

Harness uses JEXL expressions instead of Spinnaker SpEL:
- Spinnaker `${ parameters.imageTag }` maps to `<+pipeline.variables.imageTag>`.
- Spinnaker `${ trigger.branch }` maps to `<+trigger.branch>`.
- Pipeline identifiers must contain only letters, digits, and underscores (`[a-zA-Z_][0-9a-zA-Z_]*`).
