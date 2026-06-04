using './bootstrap-translator.bicep'

param location = 'swedencentral'
param vnetName = 'agent-vnet-test'
param acaSubnetName = 'aca-translator-subnet'
param peSubnetName = 'pe-subnet'
param foundryAccountName = 'foundry64dp'
param keyVaultName = 'kv-alb-fdy-64dp'
param uniqueSuffix = '64dp'
param tags = {
  createdBy: 'foundry-translator-bootstrap'
  workload: 'foundry-to-teams'
}
