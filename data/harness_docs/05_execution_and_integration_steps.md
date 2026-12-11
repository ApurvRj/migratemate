# Harness Execution, HTTP Webhook, Wait, and Chained Pipeline Steps

## ShellScript Step (script)

Spinnaker `script` stages map to a Harness `Custom` stage with a `ShellScript` step:

```yaml
- stage:
    name: Cleanup Stale Previews
    identifier: cleanup_stale_previews
    type: Custom
    spec:
      execution:
        steps:
          - step:
              name: Run Cleanup Script
              identifier: run_cleanup_script
              type: ShellScript
              timeout: 10m
              spec:
                shell: Bash
                executionTarget: {}
                source:
                  type: Inline
                  spec:
                    script: |
                      ./scripts/cleanup.sh --env <+pipeline.variables.env>
                environmentVariables: []
                outputVariables: []
```

## Container Run Step (runJobManifest)

Spinnaker `runJobManifest` maps to a Harness `Custom` stage with a `Run` step or `K8sApply`:

```yaml
- step:
    name: Run Smoke Suite
    identifier: run_smoke_suite
    type: Run
    timeout: 15m
    spec:
      connectorRef: docker_connector
      image: acme/smoke-runner:latest
      shell: Sh
      command: |
        pytest tests/smoke
```

## Http Step (webhook)

Spinnaker `webhook` stages map to a Harness `Http` step:

```yaml
- step:
    name: Notify Slack
    identifier: notify_slack
    type: Http
    timeout: 2m
    spec:
      url: https://hooks.example.com/deploy
      method: POST
      headers:
        - key: Content-Type
          value: application/json
      requestBody: |
        {"version": "<+pipeline.variables.releaseVersion>"}
      assertion: <+httpResponseCode> == 200
```

## Wait and Chained Pipeline Stages

```yaml
- step:
    name: Wait Before Verification
    identifier: wait_before_verification
    type: Wait
    timeout: 1h
    spec:
      duration: 5m
```

```yaml
- stage:
    name: Trigger Downstream Pipeline
    identifier: trigger_downstream_pipeline
    type: Pipeline
    spec:
      org: default
      project: target_project
      pipeline: downstream_pipeline
      inputSetReferences: []
```
