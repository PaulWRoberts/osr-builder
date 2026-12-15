// Page name (first argument to aose.web.spa.page) → component.
import Index from './Index.svelte';
import Settings from './Settings.svelte';
import Sheet from './Sheet.svelte';
import Wizard from './Wizard.svelte';
import Welcome from './Welcome.svelte';
import CampaignIndex from './campaigns/Index.svelte';
import CampaignActivity from './campaigns/Activity.svelte';
import CampaignReceipt from './campaigns/Receipt.svelte';
import CampaignJoin from './campaigns/Join.svelte';
import CampaignRoster from './campaigns/Roster.svelte';
import CampaignRules from './campaigns/Rules.svelte';
import CampaignInvitation from './campaigns/Invitation.svelte';
import CampaignLeave from './campaigns/Leave.svelte';
import CampaignCharacter from './campaigns/Character.svelte';
import CampaignAwardSelect from './campaigns/AwardSelect.svelte';
import CampaignAwardAllocate from './campaigns/AwardAllocate.svelte';
import CampaignPreview from './campaigns/Preview.svelte';
import CampaignPackages from './campaigns/Packages.svelte';
import CampaignPackageEdit from './campaigns/PackageEdit.svelte';
import CampaignRetainers from './campaigns/Retainers.svelte';
import CampaignError from './campaigns/Error.svelte';
import CampaignMonsterXp from './campaigns/MonsterXp.svelte';
import CampaignTreasureXp from './campaigns/TreasureXp.svelte';
import CampaignTreasureHaul from './campaigns/TreasureHaul.svelte';
import CampaignEncounters from './campaigns/Encounters.svelte';
import CampaignEncounter from './campaigns/Encounter.svelte';
import CampaignTurnClock from './campaigns/TurnClock.svelte';
import CampaignTables from './campaigns/Tables.svelte';
import CampaignTable from './campaigns/Table.svelte';
import CampaignRolls from './campaigns/Rolls.svelte';
import CampaignSession from './campaigns/Session.svelte';
import CampaignTown from './campaigns/Town.svelte';

export const pages = {
  index: Index,
  settings: Settings,
  sheet: Sheet,
  wizard: Wizard,
  welcome: Welcome,
  'campaigns/index': CampaignIndex,
  'campaigns/activity': CampaignActivity,
  'campaigns/rolls': CampaignRolls,
  'campaigns/receipt': CampaignReceipt,
  'campaigns/join': CampaignJoin,
  'campaigns/roster': CampaignRoster,
  'campaigns/rules': CampaignRules,
  'campaigns/invitation': CampaignInvitation,
  'campaigns/leave': CampaignLeave,
  'campaigns/character': CampaignCharacter,
  'campaigns/award_select': CampaignAwardSelect,
  'campaigns/award_allocate': CampaignAwardAllocate,
  'campaigns/preview': CampaignPreview,
  'campaigns/packages': CampaignPackages,
  'campaigns/package_edit': CampaignPackageEdit,
  'campaigns/retainers': CampaignRetainers,
  'campaigns/error': CampaignError,
  'campaigns/monster_xp': CampaignMonsterXp,
  'campaigns/treasure_xp': CampaignTreasureXp,
  'campaigns/treasure_haul': CampaignTreasureHaul,
  'campaigns/encounters': CampaignEncounters,
  'campaigns/encounter': CampaignEncounter,
  'campaigns/clock': CampaignTurnClock,
  'campaigns/tables': CampaignTables,
  'campaigns/table': CampaignTable,
  'campaigns/session': CampaignSession,
  'campaigns/town': CampaignTown,
};
