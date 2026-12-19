# frozen_string_literal: true

module OpenProject
  module MahabirProcurement
    class Engine < ::Rails::Engine
      engine_name :openproject_mahabir_procurement

      include OpenProject::Plugins::ActsAsOpEngine

      # Provisional development target, not a claim of verified compatibility.
      register "openproject-mahabir-procurement",
               requires_openproject: "= 18.0.2" do
        inbox_route = { controller: "/open_project/mahabir_procurement/inbox", action: "show" }
        visible_to_logged_in_user = ->(_project) { User.current.logged? }

        menu :global_menu,
             :mahabir_procurement_inbox,
             inbox_route,
             caption: "Procurement <mahabir-procurement-inbox-badge></mahabir-procurement-inbox-badge>".html_safe,
             html: { title: "Procurement" },
             after: :my_page,
             icon: :package,
             skip_permissions_check: true,
             if: visible_to_logged_in_user

        menu :top_menu,
             :mahabir_procurement_inbox,
             inbox_route,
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
