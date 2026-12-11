# Harness Approval and Canary Verify Steps

## HarnessApproval Step (manualJudgment)

Spinnaker `manualJudgment` maps to a Harness `Approval` stage containing a `HarnessApproval` step.

```yaml
- stage:
    name: Approve Production Rollout
    identifier: approve_production_rollout
    type: Approval
    spec:
      execution:
        steps:
          - step:
              name: Manual Approval
              identifier: manual_approval
              type: HarnessApproval
              timeout: 1d
              spec:
                approvalMessage: Verify canary metrics before promoting <+pipeline.variables.releaseVersion>.
                includePipelineExecutionHistory: true
                approvers:
                  userGroups:
                    - account._account_admin
                  minimumCount: 1
                  disallowPipelineExecutor: false
                approverInputs: []
```

## Continuous Verification Verify Step (kayentaCanary)

Spinnaker `kayentaCanary` maps to a Harness Canary `Deployment` stage with a `Verify` step inside `execution.steps` that evaluates health metrics (such as Prometheus) before rolling out fully.

```yaml
- step:
    name: Verify Canary Health
    identifier: verify_canary_health
    type: Verify
    timeout: 15m
    spec:
      isMultiServicesOrEnvs: false
      type: Canary
      monitoredService:
        type: Default
        spec: {}
      spec:
        sensitivity: MEDIUM
        duration: 15m
        deploymentTag: <+pipeline.variables.releaseVersion>
```
