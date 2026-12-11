# Harness Pipeline Triggers

## Git Webhook Trigger (git)

Spinnaker `git` triggers map to Harness `Webhook` triggers with branch matching:

```yaml
trigger:
  name: Git Main Trigger
  identifier: git_main_trigger
  enabled: true
  source:
    type: Webhook
    spec:
      type: Github
      spec:
        connectorRef: github_connector
        repoName: acme/payments-api
        autoAbortPreviousExecutions: false
        payloadConditions:
          - key: targetBranch
            operator: Equals
            value: main
        headerConditions: []
        actions: []
```

## Docker Artifact Trigger (docker) and Cron Trigger (cron)

```yaml
trigger:
  name: Docker Release Trigger
  identifier: docker_release_trigger
  enabled: true
  source:
    type: Artifact
    spec:
      type: DockerRegistry
      spec:
        connectorRef: docker_connector
        imagePath: acme/checkout-service
        tagRegex: ^v[0-9]+\.[0-9]+\.[0-9]+$
```

```yaml
trigger:
  name: Nightly Cron Trigger
  identifier: nightly_cron_trigger
  enabled: true
  source:
    type: Scheduled
    spec:
      type: Cron
      spec:
        expression: 0 2 * * *
```
