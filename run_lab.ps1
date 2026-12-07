$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PATH = "$env:LOCALAPPDATA\Programs\kind;$env:PATH"

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

$clusters = kind get clusters
if ($LASTEXITCODE -ne 0) {
    throw 'kind is unavailable'
}
if ($clusters -notcontains 'lab5') {
    $clusterLog = Join-Path $logDir 'cluster-create.log'
    $previousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    kind create cluster --name lab5 --config k8s/kind-config.yaml *> $clusterLog
    $clusterExitCode = $LASTEXITCODE
    $ErrorActionPreference = $previousErrorActionPreference
    Get-Content $clusterLog
    if ($clusterExitCode -ne 0) {
        throw 'kind cluster creation failed'
    }
}

$buildLog = Join-Path $logDir 'docker-build.log'
$previousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
docker build -t hw5-skill-pairs:local . *> $buildLog
$buildExitCode = $LASTEXITCODE
$ErrorActionPreference = $previousErrorActionPreference
Get-Content $buildLog
if ($buildExitCode -ne 0) {
    throw 'Docker image build failed'
}
$previousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
kind load docker-image hw5-skill-pairs:local --name lab5
$loadExitCode = $LASTEXITCODE
$ErrorActionPreference = $previousErrorActionPreference
if ($loadExitCode -ne 0) {
    throw 'Loading the image into kind failed'
}
$previousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$rustfsImportCommand = 'docker save rustfs/rustfs:latest | docker exec -i lab5-control-plane ctr --namespace=k8s.io images import --platform linux/amd64 --snapshotter=overlayfs -'
& $env:ComSpec /c $rustfsImportCommand
$loadExitCode = $LASTEXITCODE
$ErrorActionPreference = $previousErrorActionPreference
if ($loadExitCode -ne 0) {
    throw 'Loading the RustFS image into kind failed'
}

kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/resource-quota.yaml
kubectl apply -f k8s/priority-classes.yaml
kubectl delete deployment minio -n lab5 --ignore-not-found=true --wait=true
if ($LASTEXITCODE -ne 0) {
    throw 'Could not remove the previous MinIO deployment'
}
kubectl delete service minio -n lab5 --ignore-not-found=true --wait=true
if ($LASTEXITCODE -ne 0) {
    throw 'Could not remove the previous MinIO service'
}
kubectl delete pvc minio-data -n lab5 --ignore-not-found=true --wait=true
if ($LASTEXITCODE -ne 0) {
    throw 'Could not remove the previous MinIO claim'
}
$existingSecret = kubectl get secret rustfs-credentials -n lab5 --ignore-not-found=true -o name
if ($LASTEXITCODE -ne 0) {
    throw 'Could not inspect MinIO credentials'
}
if (-not $existingSecret) {
    $accessKey = $env:RUSTFS_ACCESS_KEY
    $secretKey = $env:RUSTFS_SECRET_KEY
    if (-not $accessKey) {
        $accessKey = [guid]::NewGuid().ToString('N')
    }
    if (-not $secretKey) {
        $secretKey = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
    }
    $secretYaml = kubectl create secret generic rustfs-credentials -n lab5 --from-literal="access-key=$accessKey" --from-literal="secret-key=$secretKey" --dry-run=client -o yaml
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not generate MinIO credentials Secret'
    }
    $secretYaml | kubectl apply -f -
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not create MinIO credentials Secret'
    }
}
kubectl apply -f k8s/rustfs.yaml
kubectl rollout status deployment/rustfs -n lab5 --timeout=5m
if ($LASTEXITCODE -ne 0) {
    kubectl describe pods -l app=rustfs -n lab5
    kubectl logs deployment/rustfs -n lab5
    throw 'RustFS did not become ready'
}

kubectl delete job load-dataset skill-map skill-reduce -n lab5 --ignore-not-found=true
kubectl delete pod oom-test cpu-holder cpu-waiter priority-low priority-high -n lab5 --ignore-not-found=true

kubectl apply -f k8s/upload-job.yaml
kubectl wait --for=condition=complete job/load-dataset -n lab5 --timeout=5m
if ($LASTEXITCODE -ne 0) {
    kubectl describe job/load-dataset -n lab5
    kubectl logs job/load-dataset -n lab5
    throw 'Dataset upload job failed'
}
kubectl logs job/load-dataset -n lab5 2>&1 | Tee-Object (Join-Path $logDir 'upload.log')

kubectl apply -f k8s/map-job.yaml
kubectl wait --for=condition=complete job/skill-map -n lab5 --timeout=10m
if ($LASTEXITCODE -ne 0) {
    kubectl describe job/skill-map -n lab5
    kubectl logs -l job-name=skill-map -n lab5 --all-containers=true --prefix=true
    throw 'Map job failed'
}
kubectl logs -l job-name=skill-map -n lab5 --all-containers=true --prefix=true 2>&1 | Tee-Object (Join-Path $logDir 'map.log')

kubectl apply -f k8s/reduce-job.yaml
kubectl wait --for=condition=complete job/skill-reduce -n lab5 --timeout=5m
if ($LASTEXITCODE -ne 0) {
    kubectl describe job/skill-reduce -n lab5
    kubectl logs job/skill-reduce -n lab5
    throw 'Reduce job failed'
}
kubectl logs job/skill-reduce -n lab5 2>&1 | Tee-Object (Join-Path $logDir 'reduce.log')
kubectl get jobs,pods,pvc,resourcequota -n lab5 -o wide 2>&1 | Tee-Object (Join-Path $logDir 'workloads.log')

kubectl apply -f k8s/oom-test.yaml
$oomKilled = $false
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    $podJson = kubectl get pod oom-test -n lab5 -o json
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not inspect oom-test pod'
    }
    $pod = $podJson | ConvertFrom-Json
    $statuses = $pod.status.containerStatuses
    if ($statuses -and $statuses[0].state.terminated.reason -eq 'OOMKilled') {
        $oomKilled = $true
        break
    }
    if ($pod.status.phase -eq 'Failed' -and $statuses[0].state.terminated.reason -ne 'OOMKilled') {
        kubectl describe pod oom-test -n lab5
        throw "OOM experiment failed with reason $($statuses[0].state.terminated.reason)"
    }
    Start-Sleep -Seconds 2
}
kubectl describe pod oom-test -n lab5 2>&1 | Tee-Object (Join-Path $logDir 'oom-status.log')
kubectl logs pod/oom-test -n lab5 2>&1 | Tee-Object (Join-Path $logDir 'oom.log')
if (-not $oomKilled) {
    throw 'oom-test did not reach OOMKilled'
}
kubectl get pod oom-test -n lab5 -o json 2>&1 | Tee-Object (Join-Path $logDir 'oom-pod.json')

& (Join-Path $PSScriptRoot 'run_scheduling.ps1')
