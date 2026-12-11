# Harness Rollback Steps and Failure Strategies

## K8sRollingRollback and Stage Rollback Steps

Spinnaker `undoRolloutManifest` and `rollbackCluster` map to Harness `K8sRollingRollback` steps inside `rollbackSteps` or a `failureStrategies` block.

```yaml
- stage:
    name: Rollback Staging
    identifier: rollback_staging
    type: Deployment
    spec:
      deploymentType: Kubernetes
      execution:
        steps:
          - step:
              name: Undo Rollout
              identifier: undo_rollout
              type: K8sRollingRollback
              timeout: 10m
              spec:
                pruningEnabled: false
```

## Stage Failure Strategies

Every Harness stage can define `failureStrategies` to trigger automatic rollback or manual intervention on errors:

```yaml
failureStrategies:
  - onFailure:
      errors:
        - AllErrors
      action:
        type: StageRollback
```
