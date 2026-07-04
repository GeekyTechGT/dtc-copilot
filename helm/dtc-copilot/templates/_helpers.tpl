{{/* Chart name, truncated for use in resource names */}}
{{- define "dtc-copilot.name" -}}
{{- .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Fully qualified app name (release + chart name) */}}
{{- define "dtc-copilot.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "dtc-copilot.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "dtc-copilot.labels" -}}
helm.sh/chart: {{ include "dtc-copilot.chart" . }}
app.kubernetes.io/name: {{ include "dtc-copilot.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "dtc-copilot.selectorLabels" -}}
app.kubernetes.io/name: {{ include "dtc-copilot.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "dtc-copilot.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "dtc-copilot.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/* The secret name that holds LLM_API_KEY: either user-provided or the one this chart creates */}}
{{- define "dtc-copilot.secretName" -}}
{{- if .Values.secret.existingSecretName -}}
{{- .Values.secret.existingSecretName -}}
{{- else -}}
{{- printf "%s-secret" (include "dtc-copilot.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "dtc-copilot.image" -}}
{{- printf "%s:%s" .Values.image.repository (.Values.image.tag | default .Chart.AppVersion) -}}
{{- end -}}
