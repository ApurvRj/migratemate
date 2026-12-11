# Harness CD Kubernetes Deployment and Service Manifests

## K8sRollingDeploy Deployment Stage

Spinnaker `deployManifest` maps to a Harness `Deployment` stage with `deploymentType: Kubernetes`, `service`, `environment`, and `execution.steps` containing `K8sRollingDeploy`.

```yaml
- stage:
    name: Deploy to Staging
    identifier: deploy_to_staging
    type: Deployment
    spec:
      deploymentType: Kubernetes
      service:
        serviceRef: payments_api
        serviceInputs:
          serviceDefinition:
            type: Kubernetes
            spec:
              artifacts:
                primary:
                  primaryArtifactRef: primary_image
                  sources:
                    - identifier: primary_image
                      type: DockerRegistry
                      spec:
                        connectorRef: docker_connector
                        imagePath: acme/payments-api
                        tag: <+pipeline.variables.imageTag>
      environment:
        environmentRef: staging
        deployToAll: false
        infrastructureDefinitions:
          - identifier: k8s_staging_infra
            inputs:
              identifier: k8s_staging_infra
              type: KubernetesDirect
              spec:
                connectorRef: k8s_staging
                namespace: <+pipeline.variables.namespace>
      execution:
        steps:
          - step:
              name: Rollout Deployment
              identifier: rollout_deployment
              type: K8sRollingDeploy
              timeout: 10m
              spec:
                skipDryRun: false
                pruningEnabled: false
        rollbackSteps:
          - step:
              name: Rollback Rollout
              identifier: rollback_rollout
              type: K8sRollingRollback
              timeout: 10m
              spec:
                pruningEnabled: false
```

## K8sCanaryDeploy and K8sBlueGreenDeploy Strategies

When Spinnaker `deployManifest` enables `trafficManagement`:
- Canary strategy uses `K8sCanaryDeploy` followed by `K8sCanaryDelete` or `K8sRollingDeploy`.
- Blue/Green (`redblack`) strategy uses `K8sBlueGreenDeploy` followed by `K8sBGSwapServices`.

```yaml
execution:
  steps:
    - step:
        name: Canary Deployment
        identifier: canary_deployment
        type: K8sCanaryDeploy
        timeout: 10m
        spec:
          instanceSelection:
            type: Count
            spec:
              count: 1
          skipDryRun: false
```

## Helm Chart and Kustomize Manifests (bakeManifest)

In Harness CD, Spinnaker `bakeManifest` (Helm3/Kustomize rendering) is modeled inside the Service `manifests` definition rather than a standalone bake stage:

```yaml
serviceDefinition:
  type: Kubernetes
  spec:
    manifests:
      - manifest:
          identifier: helm_chart
          type: HelmChart
          spec:
            store:
              type: Http
              spec:
                connectorRef: helm_repo_connector
            chartName: payments-api
            helmVersion: V3
            valuesPaths:
              - values.yaml
```
