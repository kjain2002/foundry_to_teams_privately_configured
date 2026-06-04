using './bootstrap.bicep'

// Filled in from discovered resources in
//   sub  6ba7f093-71ac-4b6d-8555-441a13f969c0  (MCAPS-Hybrid-REQ-137983-2025-khushijain)
//   rg   rg-albemarle-private-foundry-teams-swc
param apimName            = 'apim-albemarle-foundry-64dp'     // existing APIM (Developer SKU, External VNet)
param publisherEmail      = 'khushijain@microsoft.com'        // matches existing APIM
param publisherName       = 'Albemarle'                       // matches existing APIM
param apimSku             = 'Developer'
param apimCapacity        = 1
param vnetName            = 'agent-vnet-test'
param apimSubnetName      = 'apim-subnet'
param foundryAccountName  = 'foundry64dp'                     // the AIServices account behind APIM
param tags                = {
  workload: 'foundry-bot-bridge'
  owner:    'platform-team'
}
