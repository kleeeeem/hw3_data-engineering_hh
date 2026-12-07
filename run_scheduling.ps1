$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

kubectl delete pod cpu-holder cpu-waiter priority-low priority-high quota-rejected -n lab5 --ignore-not-found=true --wait=true
if ($LASTEXITCODE -ne 0) {
    throw 'Could not clean up previous scheduling test pods'
}

kubectl apply -f k8s/cpu-holder.yaml
kubectl wait --for=condition=Ready pod/cpu-holder -n lab5 --timeout=2m
if ($LASTEXITCODE -ne 0) {
    throw 'CPU holder did not become ready'
}
kubectl apply -f k8s/cpu-waiter.yaml
$sawCpuWait = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    $podJson = kubectl get pod cpu-waiter -n lab5 -o json
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not inspect cpu-waiter pod'
    }
    $pod = $podJson | ConvertFrom-Json
    if ($pod.status.conditions | Where-Object { $_.type -eq 'PodScheduled' -and $_.status -eq 'False' -and $_.reason -eq 'Unschedulable' }) {
        $sawCpuWait = $true
        break
    }
    Start-Sleep -Seconds 2
}
kubectl get events -n lab5 --field-selector involvedObject.name=cpu-waiter,reason=FailedScheduling --sort-by=.lastTimestamp 2>&1 | Tee-Object (Join-Path $logDir 'cpu-wait-events.log')
kubectl get pods cpu-holder cpu-waiter -n lab5 -o wide 2>&1 | Tee-Object (Join-Path $logDir 'cpu-wait-status.log')
if (-not $sawCpuWait) {
    throw 'CPU waiter was not observed Pending with an unschedulable condition'
}
kubectl delete pod cpu-holder -n lab5 --wait=true
kubectl wait --for=condition=Ready pod/cpu-waiter -n lab5 --timeout=2m
if ($LASTEXITCODE -ne 0) {
    throw 'CPU waiter did not start after resources were released'
}
kubectl get pod cpu-waiter -n lab5 -o wide 2>&1 | Tee-Object (Join-Path $logDir 'cpu-wait-released.log')
kubectl delete pod cpu-waiter -n lab5 --wait=true

kubectl apply -f k8s/priority-low.yaml
kubectl wait --for=condition=Ready pod/priority-low -n lab5 --timeout=2m
if ($LASTEXITCODE -ne 0) {
    throw 'Low-priority pod did not become ready'
}
kubectl apply -f k8s/priority-high.yaml
kubectl wait --for=condition=Ready pod/priority-high -n lab5 --timeout=2m
if ($LASTEXITCODE -ne 0) {
    kubectl describe pod priority-high -n lab5
    throw 'High-priority pod did not become ready'
}
kubectl get events -n lab5 --field-selector involvedObject.name=priority-low,reason=Preempted --sort-by=.lastTimestamp -o wide 2>&1 | Select-Object -Last 1 | Tee-Object (Join-Path $logDir 'priority-events.log')
kubectl get pod priority-high -n lab5 -o wide 2>&1 | Tee-Object (Join-Path $logDir 'priority-status.log')
$preemptionEvent = kubectl get events -n lab5 --field-selector involvedObject.name=priority-low,reason=Preempted -o json
if ($LASTEXITCODE -ne 0) {
    throw 'Could not inspect priority preemption events'
}
if (-not ($preemptionEvent | ConvertFrom-Json).items) {
    throw 'Low-priority pod was not preempted'
}
kubectl delete pod priority-high -n lab5 --wait=true

$previousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$quotaOutput = kubectl apply -f k8s/quota-test.yaml 2>&1
$quotaExitCode = $LASTEXITCODE
$ErrorActionPreference = $previousErrorActionPreference
$quotaOutput | Set-Content -Path (Join-Path $logDir 'quota.log') -Encoding utf8
if ($quotaExitCode -eq 0 -or (($quotaOutput -join "`n") -notmatch 'exceeded quota')) {
    throw 'Quota test did not fail with an exceeded quota error'
}
kubectl get resourcequota lab5-quota -n lab5 -o yaml 2>&1 | Tee-Object (Join-Path $logDir 'quota-status.yaml')
