# frozen_string_literal: true

module OpenProject
  module MahavirProcurement
    class Engine < ::Rails::Engine
      engine_name :openproject_mahavir_procurement

      include OpenProject::Plugins::ActsAsOpEngine

      register "openproject-mahavir-procurement",
               author_url: "https://mahavirshreeinternational.com",
               requires_openproject: ">= 17.0.0" do
        visible_to_logged_in_user = ->(*) { User.current.logged? }

        project_module :mahavir_procurement do
          permission :view_mahavir_procurement,
                     { mahavir_procurement: %i[
                       show context notification_count project_index project_frame
                       project_context project_requests
                     ] },
                     permissible_on: :project,
                     require: :member
        end

        menu :project_menu,
             :mahavir_project_procurements,
             { controller: "/mahavir_procurement", action: "project_index" },
             caption: "Procurements",
             after: :work_packages,
             icon: :package,
             skip_permissions_check: true,
             if: ->(project) { User.current.logged? && project.visible?(User.current) }

        menu :global_menu,
             :mahavir_procurement_inbox,
             { controller: "/mahavir_procurement", action: "inbox" },
             caption: "Procurement",
             after: :my_page,
             icon: :package,
             skip_permissions_check: true,
             if: visible_to_logged_in_user

        menu :top_menu,
             :mahavir_procurement_inbox,
             { controller: "/mahavir_procurement", action: "inbox" },
             caption: "Procurement",
             context: :my,
             after: :my_page,
             icon: :package,
             skip_permissions_check: true,
             if: visible_to_logged_in_user
      end
    end
  end
end
